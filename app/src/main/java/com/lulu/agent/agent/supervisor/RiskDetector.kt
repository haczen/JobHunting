package com.lulu.agent.agent.supervisor

import android.view.accessibility.AccessibilityNodeInfo
import java.util.ArrayDeque

/**
 * 平台风控特征侦测引擎
 */
object RiskDetector {

    enum class RiskType(val description: String) {
        CAPTCHA_SLIDER("滑动拼图验证码"),
        FREQUENT_OPERATION("操作过于频繁限制"),
        FACE_RECOGNITION("人脸实名核验"),
        ACCOUNT_RESTRICTED("账号状态异常阻断"),
        IP_BLOCKED("网络异常/IP环境风险")
    }

    data class DetectionResult(
        val type: RiskType,
        val matchedKeyword: String,
        val isCritical: Boolean = true // 是否必须立即强制拉闸
    )

    // 各类风控特征关键词库
    private val sliderKeywords = listOf(
        "拖动下方滑块", "拖动滑块完成拼图", "按住滑块完成验证",
        "请拖动滑块完成拼图", "请拖动滑块完成验证", "滑动拼图验证",
        "请完成滑动验证", "请完成安全验证"
    )
    private val genericSliderKeywords = listOf("拖动滑块", "按住滑块", "滑动验证")
    private val sliderContextKeywords = listOf("拼图", "安全验证", "完成验证", "校验", "验证码")

    private val frequentKeywords = listOf(
        "操作过于频繁", "访问过于频繁", "操作频繁", "请求过于频繁",
        "操作太频繁", "请求太频繁", "你的操作太快了", "歇一歇再试"
    )

    private val faceKeywords = listOf(
        "请进行人脸识别", "请进行人脸验证", "请完成人脸验证", "请完成人脸核验",
        "请使用人脸验证", "请进行实名核验", "请完成人脸识别", "请扫脸认证", "立即扫脸认证"
    )
    private val genericFaceKeywords = listOf("人脸识别", "人脸验证", "实名核验", "扫脸认证")
    private val faceInstructionRegex = Regex(
        "(?:请|需要|立即|进行|完成|开启|通过)[^。！？\\n]{0,8}(?:人脸识别|人脸验证|实名核验|扫脸认证)" +
            "|(?:人脸识别|人脸验证|实名核验|扫脸认证)[^。！？\\n]{0,8}(?:验证|认证|核验)"
    )

    private val accountKeywords = listOf(
        "账号已被限制", "账号存在异常", "账号被限制", "账号受限", "账号已锁定",
        "暂停打招呼功能", "账号已被封禁", "已被封禁", "已达今日沟通上限", "账号功能受限"
    )

    private val ipKeywords = listOf(
        "网络环境存在异常", "当前网络环境异常", "IP地址异常", "IP环境风险", "网络异常，请完成验证"
    )
    private val frequentContextKeywords = listOf(
        "暂时限制", "访问受限", "账号受限", "请稍后再试", "重新验证", "风险验证", "限制操作"
    )
    private val modalActionKeywords = setOf("知道了", "我知道了", "确定", "去验证", "立即验证", "重新验证")

    /**
     * 基于文本流侦测风控
     */
    fun detectFromText(text: String): DetectionResult? {
        if (text.isBlank()) return null

        for (kw in sliderKeywords) {
            if (text.contains(kw)) return DetectionResult(RiskType.CAPTCHA_SLIDER, kw)
        }
        for (kw in genericSliderKeywords) {
            if (text.contains(kw) && sliderContextKeywords.any { context -> text.contains(context) }) {
                return DetectionResult(RiskType.CAPTCHA_SLIDER, kw)
            }
        }
        for (kw in faceKeywords) {
            if (text.contains(kw)) return DetectionResult(RiskType.FACE_RECOGNITION, kw)
        }
        for (kw in genericFaceKeywords) {
            val match = faceInstructionRegex.find(text)
            if (match != null && match.value.contains(kw)) {
                return DetectionResult(RiskType.FACE_RECOGNITION, kw)
            }
        }
        for (kw in frequentKeywords) {
            if (text.contains(kw) && frequentContextKeywords.any { context -> text.contains(context) }) {
                return DetectionResult(RiskType.FREQUENT_OPERATION, kw)
            }
        }
        for (kw in accountKeywords) {
            if (text.contains(kw)) return DetectionResult(RiskType.ACCOUNT_RESTRICTED, kw)
        }
        for (kw in ipKeywords) {
            if (text.contains(kw)) return DetectionResult(RiskType.IP_BLOCKED, kw)
        }

        return null
    }

    /**
     * 基于页面无障碍节点树全量扫描风控元素
     */
    fun detectFromNode(root: AccessibilityNodeInfo?): DetectionResult? {
        if (root == null) return null

        val (nodeText, hasModalAction) = collectNodeEvidence(root)
        val result = detectFromText(nodeText)
            ?: if (hasModalAction) {
                frequentKeywords.firstOrNull { nodeText.contains(it) }?.let {
                    DetectionResult(RiskType.FREQUENT_OPERATION, it)
                } ?: genericFaceKeywords.firstOrNull { nodeText.contains(it) }?.let {
                    DetectionResult(RiskType.FACE_RECOGNITION, it)
                }
            } else {
                null
            }
            ?: return null
        // "操作过于频繁" 等文字也可能出现在普通说明中，要求同时出现拦截弹窗操作。
        if (result.type == RiskType.FREQUENT_OPERATION && !hasModalAction) return null
        return result
    }

    private fun collectNodeEvidence(root: AccessibilityNodeInfo): Pair<String, Boolean> {
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(AccessibilityNodeInfo.obtain(root))
        val text = StringBuilder()
        var hasModalAction = false
        var visited = 0
        while (queue.isNotEmpty() && visited < 1200 && text.length < 30000) {
            val node = queue.removeFirst()
            visited++
            val nodeText = node.text?.toString().orEmpty()
            val contentDescription = node.contentDescription?.toString().orEmpty()
            text.append(nodeText).append(' ').append(contentDescription).append(' ')
            val exactAction = nodeText.trim() in modalActionKeywords || contentDescription.trim() in modalActionKeywords
            if (node.isClickable && exactAction) {
                hasModalAction = true
            }
            for (index in 0 until node.childCount) {
                node.getChild(index)?.let(queue::addLast)
            }
            node.recycle()
        }
        while (queue.isNotEmpty()) queue.removeFirst().recycle()
        return text.toString() to hasModalAction
    }
}
