package com.lulu.agent.ui.update

import com.google.gson.JsonParser
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileOutputStream
import java.io.BufferedInputStream
import java.io.BufferedOutputStream
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.io.IOException
import java.security.MessageDigest
import android.util.Log

/** GitHub Releases version lookup and integrity-checked APK download. */
object AppUpdateChecker {
    private const val TAG = "AppUpdateChecker"
    private const val RELEASE_API = "https://api.github.com/repos/haczen/JobHunting/releases/latest"
    private const val APK_ASSET_NAME = "app-debug.apk"
    private const val MAX_RELEASE_JSON_BYTES = 2 * 1024 * 1024
    private const val MAX_RELEASE_HTML_BYTES = 2 * 1024 * 1024
    private const val MAX_ASSET_HTML_BYTES = 512 * 1024
    private const val MAX_APK_BYTES = 150L * 1024L * 1024L
    private const val MAX_REDIRECTS = 5
    private val versionPattern = Regex("^v?(\\d+)\\.(\\d+)\\.(\\d+)(?:-([0-9A-Za-z.-]+))?(?:\\+[0-9A-Za-z.-]+)?$")
    private val sha256Pattern = Regex("^[0-9a-fA-F]{64}$")

    data class ReleaseInfo(
        val version: String,
        val downloadUrl: String,
        val sha256: String,
        val apkSize: Long,
        val releaseNotes: String
    )

    fun fetchLatestRelease(): ReleaseInfo {
        return try {
            fetchLatestFromApi()
        } catch (apiError: Exception) {
            if (apiError is java.util.concurrent.CancellationException) throw apiError
            Log.w(TAG, "Releases API unavailable, falling back to the public release page: ${apiError.message}")
            try {
                fetchLatestFromReleasePage()
            } catch (pageError: Exception) {
                if (pageError is java.util.concurrent.CancellationException) throw pageError
                Log.e(TAG, "Both GitHub update sources failed", pageError)
                throw IllegalStateException(
                    "GitHub 更新检查暂不可用：${pageError.message ?: apiError.message.orEmpty()}",
                    pageError
                )
            }
        }
    }

    private fun fetchLatestFromApi(): ReleaseInfo {
        val connection = URL(RELEASE_API).openConnection() as HttpURLConnection
        connection.connectTimeout = 10_000
        connection.readTimeout = 15_000
        connection.requestMethod = "GET"
        connection.setRequestProperty("Accept", "application/vnd.github+json")
        connection.setRequestProperty("User-Agent", "JobHunter-Android-Update")
        connection.setRequestProperty("X-GitHub-Api-Version", "2022-11-28")
        try {
            val status = connection.responseCode
            check(status == HttpURLConnection.HTTP_OK) { "GitHub Releases 请求失败（HTTP $status）" }
            val contentLength = connection.contentLengthLong
            check(contentLength <= MAX_RELEASE_JSON_BYTES) { "Release 信息超出大小限制" }
            val bodyBytes = ByteArrayOutputStream()
            connection.inputStream.use { input ->
                val buffer = ByteArray(8192)
                var total = 0
                while (true) {
                    val count = input.read(buffer)
                    if (count < 0) break
                    total += count
                    check(total <= MAX_RELEASE_JSON_BYTES) { "Release 信息超出大小限制" }
                    bodyBytes.write(buffer, 0, count)
                }
            }
            val body = bodyBytes.toString(Charsets.UTF_8.name())
            return parseLatestRelease(body)
        } finally {
            connection.disconnect()
        }
    }

    private fun fetchLatestFromReleasePage(): ReleaseInfo {
        val latestPage = openHttpConnection("https://github.com/haczen/JobHunting/releases/latest")
        val tag: String
        try {
            check(latestPage.responseCode == HttpURLConnection.HTTP_OK) { "GitHub Release 页面请求失败" }
            val finalUri = latestPage.url.toURI()
            check(finalUri.scheme == "https" && finalUri.host == "github.com") { "Release 页面跳转到了非 GitHub 地址" }
            tag = finalUri.path.substringAfterLast('/')
            require(versionPattern.matches(tag)) { "GitHub 返回的 Release 标签无效" }
            readBounded(latestPage, MAX_RELEASE_HTML_BYTES)
        } finally {
            latestPage.disconnect()
        }

        val assetsPage = openHttpConnection("https://github.com/haczen/JobHunting/releases/expanded_assets/$tag")
        val html: String
        try {
            check(assetsPage.responseCode == HttpURLConnection.HTTP_OK) { "GitHub Release 附件页请求失败" }
            val finalUri = assetsPage.url.toURI()
            check(finalUri.scheme == "https" && finalUri.host == "github.com") { "Release 附件页跳转到了非 GitHub 地址" }
            html = readBounded(assetsPage, MAX_ASSET_HTML_BYTES)
        } finally {
            assetsPage.disconnect()
        }

        val release = parseReleasePageAssets(tag, html, assetSizeFromHead(tag))
        return release
    }

    internal fun parseReleasePageAssets(tag: String, html: String, apkSize: Long): ReleaseInfo {
        require(versionPattern.matches(tag)) { "GitHub 返回的 Release 标签无效" }
        val apkPath = Regex("href=\"([^\"]+/releases/download/${Regex.escape(tag)}/app-debug\\.apk)\"")
            .find(html)?.groupValues?.getOrNull(1)
            ?: throw IllegalArgumentException("Release 页面中未找到 $APK_ASSET_NAME")
        val apkUrl = if (apkPath.startsWith("https://")) apkPath else "https://github.com$apkPath"
        val parsedUrl = URI(apkUrl)
        require(parsedUrl.scheme == "https" && parsedUrl.host == "github.com") {
            "APK 地址不是受信任的 GitHub HTTPS 地址"
        }
        val digest = Regex("sha256:([0-9a-fA-F]{64})")
            .find(html)?.groupValues?.getOrNull(1)
            ?: throw IllegalArgumentException("Release 页面缺少 APK SHA-256 校验值")
        require(apkSize > 0L && apkSize <= MAX_APK_BYTES) { "APK 文件大小无效" }
        return ReleaseInfo(tag.removePrefix("v"), apkUrl, digest.lowercase(), apkSize, "")
    }

    private fun assetSizeFromHead(tag: String): Long {
        val assetUrl = "https://github.com/haczen/JobHunting/releases/download/$tag/$APK_ASSET_NAME"
        val connection = openHttpConnection(assetUrl).apply { requestMethod = "HEAD" }
        try {
            check(connection.responseCode == HttpURLConnection.HTTP_OK) { "APK 大小查询失败" }
            val finalUri = connection.url.toURI()
            check(finalUri.scheme == "https" && isGitHubDownloadHost(finalUri.host.orEmpty())) {
                "APK 重定向到了非 GitHub HTTPS 地址"
            }
            return connection.contentLengthLong
        } finally {
            connection.disconnect()
        }
    }

    private fun openHttpConnection(url: String): HttpURLConnection =
        (URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 10_000
            readTimeout = 15_000
            instanceFollowRedirects = true
            setRequestProperty("User-Agent", "JobHunter-Android-Update")
            setRequestProperty("Accept", "text/html,application/json")
        }

    private fun readBounded(connection: HttpURLConnection, maxBytes: Int): String {
        check(connection.contentLengthLong <= maxBytes) { "GitHub Release 信息超出大小限制" }
        val bytes = ByteArrayOutputStream()
        connection.inputStream.use { input ->
            val buffer = ByteArray(8192)
            var total = 0
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                total += count
                check(total <= maxBytes) { "GitHub Release 信息超出大小限制" }
                bytes.write(buffer, 0, count)
            }
        }
        return bytes.toString(Charsets.UTF_8.name())
    }

    fun parseLatestRelease(json: String): ReleaseInfo {
        val release = JsonParser.parseString(json).asJsonObject
        require(!release.get("draft")?.asBoolean.orFalse()) { "最新 Release 仍是草稿" }
        require(!release.get("prerelease")?.asBoolean.orFalse()) { "最新 Release 是预发布版本" }

        val version = release.get("tag_name")?.takeIf { it.isJsonPrimitive }?.asString
            ?: throw IllegalArgumentException("Release 缺少版本标签")
        require(versionPattern.matches(version)) { "Release 版本号格式无效：$version" }

        val assets = release.getAsJsonArray("assets")
            ?: throw IllegalArgumentException("Release 没有 APK 附件")
        val apk = assets.asSequence()
            .map { it.asJsonObject }
            .firstOrNull { it.get("name")?.asString == APK_ASSET_NAME }
            ?: throw IllegalArgumentException("Release 中未找到 $APK_ASSET_NAME")

        val downloadUrl = apk.get("browser_download_url")?.asString
            ?: throw IllegalArgumentException("APK 下载地址无效")
        val parsedUrl = URI(downloadUrl)
        require(parsedUrl.scheme == "https" && parsedUrl.host == "github.com") {
            "APK 地址不是受信任的 GitHub HTTPS 地址"
        }

        val size = apk.get("size")?.asLong ?: 0L
        require(size > 0L && size <= MAX_APK_BYTES) { "APK 文件大小无效" }
        val digest = apk.get("digest")?.asString.orEmpty().removePrefix("sha256:")
        require(sha256Pattern.matches(digest)) { "Release 没有有效的 APK SHA-256 校验值" }

        return ReleaseInfo(
            version = version.removePrefix("v"),
            downloadUrl = downloadUrl,
            sha256 = digest.lowercase(),
            apkSize = size,
            releaseNotes = release.get("body")?.takeIf { it.isJsonPrimitive }?.asString.orEmpty()
        )
    }

    /** Positive means [candidate] is newer than [current]. */
    fun compareVersions(candidate: String, current: String): Int {
        val candidateVersion = parseVersion(candidate)
        val currentVersion = parseVersion(current)
        for (index in 0..2) {
            val comparison = candidateVersion.numeric[index].compareTo(currentVersion.numeric[index])
            if (comparison != 0) return comparison
        }
        if (candidateVersion.prerelease == null && currentVersion.prerelease != null) return 1
        if (candidateVersion.prerelease != null && currentVersion.prerelease == null) return -1
        return comparePrerelease(candidateVersion.prerelease, currentVersion.prerelease)
    }

    fun downloadApk(release: ReleaseInfo, destination: File, onProgress: (Int) -> Unit): File {
        var lastNetworkError: IOException? = null
        repeat(2) { attempt ->
            try {
                return downloadApkOnce(release, destination, onProgress)
            } catch (error: IOException) {
                lastNetworkError = error
                if (attempt == 0) Thread.sleep(1_500L)
            }
        }
        throw IOException("APK 下载网络中断，自动重试后仍未完成", lastNetworkError)
    }

    private fun downloadApkOnce(release: ReleaseInfo, destination: File, onProgress: (Int) -> Unit): File {
        val parent = destination.parentFile ?: throw IllegalArgumentException("更新缓存目录无效")
        check(parent.exists() || parent.mkdirs()) { "创建更新缓存目录失败" }
        parent.listFiles()
            ?.filter { it != destination && (it.extension == "apk" || it.name.endsWith(".apk.part")) }
            ?.forEach { it.delete() }
        val partial = File(parent, destination.name + ".part")
        partial.delete()
        var currentUrl = URL(release.downloadUrl)
        val initialUri = currentUrl.toURI()
        require(initialUri.scheme == "https" && initialUri.host == "github.com") {
            "APK 地址不是受信任的 GitHub HTTPS 地址"
        }
        var connection: HttpURLConnection? = null

        try {
            var redirectCount = 0
            while (true) {
                val activeConnection = currentUrl.openConnection() as HttpURLConnection
                connection = activeConnection
                activeConnection.connectTimeout = 30_000
                activeConnection.readTimeout = 60_000
                activeConnection.instanceFollowRedirects = false
                activeConnection.setRequestProperty("User-Agent", "JobHunter-Android-Update")
                activeConnection.setRequestProperty("Accept", "application/octet-stream")

                val status = activeConnection.responseCode
                if (status in listOf(301, 302, 303, 307, 308)) {
                    check(redirectCount++ < MAX_REDIRECTS) { "APK 下载重定向次数过多" }
                    val location = activeConnection.getHeaderField("Location")
                        ?: throw IllegalStateException("APK 下载重定向地址无效")
                    val nextUri = currentUrl.toURI().resolve(location)
                    check(nextUri.scheme == "https" && isGitHubDownloadHost(nextUri.host.orEmpty())) {
                        "APK 重定向到了非 GitHub HTTPS 地址"
                    }
                    connection.disconnect()
                    connection = null
                    currentUrl = nextUri.toURL()
                    continue
                }
                check(status == HttpURLConnection.HTTP_OK) { "APK 下载失败（HTTP $status）" }
                break
            }

            val digest = MessageDigest.getInstance("SHA-256")
            var downloaded = 0L
            try {
                BufferedInputStream(connection!!.inputStream).use { input ->
                    BufferedOutputStream(FileOutputStream(partial)).use { output ->
                        val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
                        var lastReportedPercent = -1
                        while (true) {
                            val count = input.read(buffer)
                            if (count < 0) break
                            downloaded += count
                            check(downloaded <= MAX_APK_BYTES && downloaded <= release.apkSize) { "APK 下载大小超出预期" }
                            digest.update(buffer, 0, count)
                            output.write(buffer, 0, count)
                            val percent = ((downloaded * 100L) / release.apkSize).toInt().coerceIn(0, 100)
                            if (percent != lastReportedPercent) {
                                lastReportedPercent = percent
                                onProgress(percent)
                            }
                        }
                    }
                }
                check(downloaded == release.apkSize) { "APK 下载不完整" }
                val actualDigest = digest.digest().joinToString("") { "%02x".format(it.toInt() and 0xff) }
                check(actualDigest == release.sha256) { "APK SHA-256 校验失败" }
                if (destination.exists()) destination.delete()
                check(partial.renameTo(destination)) { "保存 APK 文件失败" }
                return destination
            } catch (error: Throwable) {
                partial.delete()
                throw error
            }
        } finally {
            connection?.disconnect()
        }
    }

    private data class ParsedVersion(val numeric: List<Int>, val prerelease: String?)

    private fun parseVersion(value: String): ParsedVersion {
        val match = versionPattern.matchEntire(value)
            ?: throw IllegalArgumentException("版本号格式无效：$value")
        return ParsedVersion(
            numeric = listOf(match.groupValues[1].toInt(), match.groupValues[2].toInt(), match.groupValues[3].toInt()),
            prerelease = match.groupValues[4].ifBlank { null }
        )
    }

    private fun comparePrerelease(left: String?, right: String?): Int {
        if (left == null || right == null) return 0
        val leftParts = left.split('.')
        val rightParts = right.split('.')
        for (index in 0 until minOf(leftParts.size, rightParts.size)) {
            val leftPart = leftParts[index]
            val rightPart = rightParts[index]
            val leftNumeric = leftPart.all { it.isDigit() }
            val rightNumeric = rightPart.all { it.isDigit() }
            val comparison = when {
                leftNumeric && rightNumeric -> compareNumericIdentifiers(leftPart, rightPart)
                leftNumeric -> -1
                rightNumeric -> 1
                else -> leftPart.compareTo(rightPart)
            }
            if (comparison != 0) return comparison
        }
        return leftParts.size.compareTo(rightParts.size)
    }

    private fun compareNumericIdentifiers(left: String, right: String): Int {
        val normalizedLeft = left.dropWhile { it == '0' }.ifEmpty { "0" }
        val normalizedRight = right.dropWhile { it == '0' }.ifEmpty { "0" }
        return normalizedLeft.length.compareTo(normalizedRight.length).takeIf { it != 0 }
            ?: normalizedLeft.compareTo(normalizedRight)
    }

    private fun isGitHubDownloadHost(host: String): Boolean =
        host == "github.com" || host.endsWith(".githubusercontent.com") ||
            host == "release-assets.githubusercontent.com" || host == "objects.githubusercontent.com"

    private fun Boolean?.orFalse(): Boolean = this == true
}
