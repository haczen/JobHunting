package com.lulu.agent.ui.update

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class AppUpdateCheckerTest {
    @Test
    fun comparesNumericVersionSegmentsInsteadOfLexicalStrings() {
        assertTrue(AppUpdateChecker.compareVersions("2.3.3", "2.3.2") > 0)
        assertTrue(AppUpdateChecker.compareVersions("2.2.10", "2.2.9") > 0)
        assertTrue(AppUpdateChecker.compareVersions("3.0.0", "2.9.99") > 0)
        assertEquals(0, AppUpdateChecker.compareVersions("v2.2.9", "2.2.9"))
    }

    @Test
    fun stableReleaseIsNewerThanPrerelease() {
        assertTrue(AppUpdateChecker.compareVersions("2.2.9", "2.2.9-rc.1") > 0)
        assertTrue(AppUpdateChecker.compareVersions("2.2.9-beta.2", "2.2.9") < 0)
        assertTrue(AppUpdateChecker.compareVersions("2.2.9-beta.10", "2.2.9-beta.2") > 0)
    }

    @Test
    fun releaseParserRequiresTrustedHttpsApkAndSha256() {
        val valid = releaseJson()
        val release = AppUpdateChecker.parseLatestRelease(valid)
        assertEquals("2.2.9", release.version)
        assertEquals("https://github.com/haczen/JobHunting/releases/download/v2.2.9/app-debug.apk", release.downloadUrl)
        assertEquals("a".repeat(64), release.sha256)
        assertEquals(1024L, release.apkSize)

        assertThrows(IllegalArgumentException::class.java) {
            AppUpdateChecker.parseLatestRelease(valid.replace("https://github.com/", "http://example.com/"))
        }
        assertThrows(IllegalArgumentException::class.java) {
            AppUpdateChecker.parseLatestRelease(valid.replace("sha256:" + "a".repeat(64), ""))
        }
    }

    @Test
    fun ignoresPrereleaseAndMalformedVersionTags() {
        assertThrows(IllegalArgumentException::class.java) {
            AppUpdateChecker.parseLatestRelease(releaseJson(prerelease = true))
        }
        assertThrows(IllegalArgumentException::class.java) {
            AppUpdateChecker.parseLatestRelease(releaseJson(tag = "latest"))
        }
    }

    @Test
    fun parsesThePublicReleaseAssetsPageWhenApiMetadataIsUnavailable() {
        val html = """
            <a href="/haczen/JobHunting/releases/download/v2.3.3/app-debug.apk">app-debug.apk</a>
            <span>sha256:${"b".repeat(64)}</span>
        """.trimIndent()

        val release = AppUpdateChecker.parseReleasePageAssets("v2.3.3", html, 2048L)
        assertEquals("2.3.3", release.version)
        assertEquals("https://github.com/haczen/JobHunting/releases/download/v2.3.3/app-debug.apk", release.downloadUrl)
        assertEquals("b".repeat(64), release.sha256)
        assertEquals(2048L, release.apkSize)

        assertThrows(IllegalArgumentException::class.java) {
            AppUpdateChecker.parseReleasePageAssets(
                "v2.3.3",
                html.replace("/haczen/JobHunting/", "https://example.com/"),
                2048L
            )
        }
    }

    private fun releaseJson(tag: String = "v2.2.9", prerelease: Boolean = false) =
        """{"tag_name":"$tag","draft":false,"prerelease":$prerelease,"body":"Fixes","assets":[{"name":"app-debug.apk","browser_download_url":"https://github.com/haczen/JobHunting/releases/download/v2.2.9/app-debug.apk","size":1024,"digest":"sha256:${"a".repeat(64)}"}]}"""
}
