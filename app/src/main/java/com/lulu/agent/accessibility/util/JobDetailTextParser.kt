package com.lulu.agent.accessibility.util

/**
 * 从无障碍树收集到的页面文本中提取岗位详情。
 * 纯 Kotlin、无 Android 依赖，便于用单元测试验证不同布局文本。
 */
object JobDetailTextParser {

    data class Parsed(
        val title: String = "",
        val company: String = "",
        val salary: String = "",
        val location: String = "",
        val description: String = ""
    )

    private val headings = listOf("职位描述", "岗位职责", "工作职责", "任职要求", "岗位要求", "职位要求", "工作内容")
    private val stopHeadings = listOf(
        "公司介绍", "工商信息", "看过的人还看过", "相似职位", "职位推荐",
        "立即沟通", "继续沟通", "聊一聊", "举报", "收藏", "分享", "展开更多", "展开", "收起"
    )
    private val salaryRegex = Regex("(?:面议|薪资面议|(?:¥|￥)?\\s*\\d+(?:\\.\\d+)?\\s*[-~到至]?\\s*\\d*(?:\\.\\d+)?\\s*(?:K|k|千|万|元/月|元/天|元/小时)(?:[^\\n]{0,8}薪)?)")
    private val locationRegex = Regex("(?:工作地点|工作地址|职位地点|地点)[:： ]*([^\\n]{2,30})")
    private val cityLineRegex = Regex("^(?:北京|上海|深圳|广州|杭州|成都|南京|武汉|苏州|西安|重庆|长沙|天津|合肥|厦门|宁波|青岛|郑州|佛山|东莞|无锡|济南|昆明|福州)(?:[·•].*)?$")
    private val metadataWords = listOf(
        "经验", "年", "学历", "不限", "在校", "应届", "本科", "专科", "大专", "硕士", "博士",
        "融资", "民营", "国企", "上市", "人以下", "人以上"
    )

    fun parse(rawLines: List<String>): Parsed {
        val lines = rawLines.asSequence()
            .flatMap { it.replace('\u00a0', ' ').lines().asSequence() }
            .map(::normalize)
            .filter { it.length >= 2 }
            .distinct()
            .take(600)
            .toList()
        if (lines.isEmpty()) return Parsed()

        val title = findTitle(lines)
        val salary = lines.firstNotNullOfOrNull { line -> salaryRegex.find(line)?.value?.trim() }.orEmpty()
        val location = lines.firstNotNullOfOrNull { line -> locationRegex.find(line)?.groupValues?.getOrNull(1)?.trim() }
            ?: lines.firstOrNull(cityLineRegex::matches).orEmpty()
        val company = findCompany(lines, title)
        val description = extractDescription(lines)
        return Parsed(title, company, salary, location, description)
    }

    private fun findTitle(lines: List<String>): String {
        val marker = lines.indexOfFirst { it.contains("职位详情") || it.contains("岗位详情") }
        val candidates = if (marker >= 0) lines.drop(marker + 1) else lines
        return candidates.firstOrNull { line ->
            line.length in 3..40 &&
                !isMetadataLine(line) &&
                !line.contains("职位详情") && !line.contains("岗位详情") &&
                !headings.any { heading -> line.contains(heading) } &&
                !line.contains("立即沟通") && !line.contains("继续沟通") &&
                !stopHeadings.any { stop -> line.contains(stop) } && !line.contains("BOSS直聘") && !line.contains("首页")
        }.orEmpty()
    }

    private fun findCompany(lines: List<String>, title: String): String {
        val labeled = lines.firstNotNullOfOrNull { line ->
            Regex("(?:公司名称|招聘企业|企业名称)[:： ]*(.+)").find(line)?.groupValues?.getOrNull(1)?.trim()
        }
        if (!labeled.isNullOrBlank()) return labeled
        val titleIndex = lines.indexOf(title)
        if (titleIndex >= 0) {
            val afterTitle = lines.drop(titleIndex + 1)
            val beforeSection = afterTitle
                .takeWhile { line ->
                    !headings.any { heading -> line.contains(heading) } &&
                        !stopHeadings.any { stop -> line.contains(stop) }
                }
                .take(8)
            val candidate = beforeSection.firstOrNull { line ->
                line.length in 2..48 && !isMetadataLine(line) &&
                    !line.contains("立即沟通") && !line.contains("继续沟通") &&
                    !headings.any { heading -> line.contains(heading) } &&
                    !stopHeadings.any { stop -> line.contains(stop) } &&
                    !line.startsWith("负责") && !line.startsWith("熟悉") &&
                    !line.startsWith("具备") && !line.startsWith("参与")
            }
            if (!candidate.isNullOrBlank()) return candidate
        }
        return ""
    }

    private fun extractDescription(lines: List<String>): String {
        val headingIndex = lines.indexOfFirst { line -> headings.any { heading -> line.contains(heading) } }
        if (headingIndex >= 0) {
            val headingLine = lines[headingIndex]
            val heading = headings.first { headingLine.contains(it) }
            val trailingText = headingLine.substringAfter(heading).trim().trimStart(':', '：', '-', '—')
            val body = buildList {
                if (trailingText.isNotBlank()) add(trailingText)
                for (line in lines.drop(headingIndex + 1)) {
                    val stopIndex = stopHeadings.map(line::indexOf).filter { it >= 0 }.minOrNull()
                    val content = if (stopIndex == null) line else line.substring(0, stopIndex).trim()
                    if (content.isNotBlank() && !content.contains("扫码下载") && !content.contains("BOSS直聘")) {
                        add(content)
                    }
                    if (stopIndex != null || stopHeadings.any { stop -> line.contains(stop) }) break
                }
            }
            return body.joinToString("\n").take(8000)
        }

        // 部分新版详情页不展示章节标题：保留较长且像职责/要求的文本节点。
        val body = lines.filter { line ->
            line.length >= 18 && !isMetadataLine(line) && stopHeadings.none { line.contains(it) } &&
                !line.contains("BOSS直聘") && !line.contains("立即沟通") && !line.contains("继续沟通")
        }
        return body.take(80).joinToString("\n").take(8000)
    }

    private fun isMetadataLine(line: String): Boolean =
        salaryRegex.containsMatchIn(line) || cityLineRegex.matches(line) ||
        locationRegex.matches(line) || (line.length <= 20 && (
            metadataWords.any { word -> line.contains(word) } || Regex("\\d+\\s*[-~至]\\s*\\d+\\s*年").containsMatchIn(line)
        ))

    private fun normalize(value: String): String = value
        .replace(Regex("[\\t\\r ]+"), " ")
        .trim()
}
