package com.lulu.agent.accessibility.task

import android.accessibilityservice.AccessibilityService
import android.graphics.Rect
import android.util.Log
import android.view.accessibility.AccessibilityNodeInfo
import com.lulu.agent.accessibility.model.ScrapedRawJob
import com.lulu.agent.accessibility.util.GestureEngine
import com.lulu.agent.accessibility.util.JobDetailTextParser
import java.util.ArrayDeque

/**
 * 单位置巡查任务（详情页）：点击卡片、确认进入详情、抓取 JD。
 *
 * 详情页判定不依赖单一 view id：BOSS 改版后 id 会变，
 * 因此同时接受「已知 id / id 后缀 / 关键按钮文案 / 薪资文案」多类信号，
 * 并在连续失败多次后兜底进入提取阶段，避免卡死在“未检测到特征元素”。
 */
class InspectDetailTask(
    private val cardClickBounds: Rect? = null,
    private val onJobScraped: ((ScrapedRawJob) -> Unit)? = null,
    private val onError: ((String) -> Unit)? = null
) : BaseAutomationTask() {

    private val tag = "InspectDetailTask"

    // 软放行阈值高于基类默认重试次数，保证验证阶段能实际进入兜底提取。
    override val maxRetryCount: Int = 8

    /** 详情页校验连续失败次数，用于兜底放行 */
    private var verifyFailures = 0

    companion object {
        private const val STEP_CLICK_CARD = 1
        private const val STEP_VERIFY_DETAIL_PAGE = 2
        private const val STEP_EXTRACT_DATA = 3

        /** 连续失败多少次后不再拦在详情页校验 */
        private const val SOFT_PASS_AFTER = 6

        private const val ID_JOB_NAME = "com.hpbr.bosszhipin:id/tv_job_name"
        private const val ID_JOB_SALARY = "com.hpbr.bosszhipin:id/tv_job_salary"
        private const val ID_LOCATION = "com.hpbr.bosszhipin:id/tv_required_location"
        private const val ID_BOSS_NAME = "com.hpbr.bosszhipin:id/tv_boss_name"
        private const val ID_BOSS_TITLE = "com.hpbr.bosszhipin:id/tv_boss_title"
        private const val ID_BOSS_LABEL = "com.hpbr.bosszhipin:id/boss_label_tv"
        private const val ID_DESCRIPTION = "com.hpbr.bosszhipin:id/tv_description"
        private const val ID_COMPANY_NAME = "com.hpbr.bosszhipin:id/tv_com_name"
        private const val ID_CHAT_BUTTON = "com.hpbr.bosszhipin:id/btn_chat"

        /** id 后缀候选：不同版本命名略有差异 */
        private val JOB_NAME_SUFFIXES = listOf("tv_job_name", "job_name", "tv_position_name")
        private val SALARY_SUFFIXES = listOf("tv_job_salary", "job_salary", "tv_salary")
        private val DESCRIPTION_SUFFIXES = listOf("tv_description", "job_description", "tv_job_desc")
        private val COMPANY_SUFFIXES = listOf("tv_com_name", "tv_company_name", "company_name")
        private val LOCATION_SUFFIXES = listOf("tv_required_location", "tv_location", "job_location")
        private val BOSS_NAME_SUFFIXES = listOf("tv_boss_name", "boss_name")
        private val BOSS_TITLE_SUFFIXES = listOf("tv_boss_title", "boss_title")
        private val BOSS_LABEL_SUFFIXES = listOf("boss_label_tv", "boss_active_status")

        /** 详情页才有的文案信号 */
        private val DETAIL_TEXT_SIGNALS = listOf(
            "立即沟通", "继续沟通", "职位描述", "岗位职责", "任职要求", "举报"
        )
    }

    override fun onStep(step: Int) {
        when (step) {
            STEP_CLICK_CARD -> handleClickCard()
            STEP_VERIFY_DETAIL_PAGE -> handleVerifyDetailPage()
            STEP_EXTRACT_DATA -> handleExtractData()
        }
    }

    private fun handleClickCard() {
        if (cardClickBounds == null) {
            sendStep(STEP_VERIFY_DETAIL_PAGE, 100L)
            return
        }

        sendTaskMessage("点击目标岗位卡片进入详情...")
        val clicked = GestureEngine.clickAt(
            service = service,
            x = cardClickBounds.centerX(),
            y = cardClickBounds.centerY(),
            onSuccess = { nextStep(900L) },
            onFail = { retryCurrentStep(400L, "点击卡片失败") }
        )

        if (!clicked) {
            retryCurrentStep(500L, "无法派发卡片点击手势")
        }
    }

    private fun handleVerifyDetailPage() {
        val root = getBossRoot(service)
        if (root == null) {
            retryCurrentStep(400L, "等待详情页渲染")
            return
        }

        val byId = hasAnyViewId(root, ID_CHAT_BUTTON, ID_JOB_NAME)
        val bySuffix = hasAnyIdSuffix(
            root,
            JOB_NAME_SUFFIXES + SALARY_SUFFIXES + listOf("btn_chat")
        )
        val byText = containsAnyText(root, DETAIL_TEXT_SIGNALS)
        val hasSalaryText = containsAnyText(
            root,
            listOf("K·", "K-", "元/天", "元/月", "薪", "万·")
        )
        root.recycle()

        if (byId || bySuffix || byText || hasSalaryText) {
            verifyFailures = 0
            Log.d(tag, "成功定位岗位详情页 (id=$byId suffix=$bySuffix text=$byText salary=$hasSalaryText)")
            nextStep(200L)
            return
        }

        verifyFailures++
        if (verifyFailures >= SOFT_PASS_AFTER) {
            Log.w(tag, "详情页特征连续 $verifyFailures 次未命中，进入兜底提取")
            nextStep(200L)
            return
        }
        retryCurrentStep(500L, "尚未检测到详情页特征元素 ($verifyFailures/$SOFT_PASS_AFTER)")
    }

    private fun handleExtractData() {
        val root = getBossRoot(service)
        if (root == null) {
            retryCurrentStep(400L, "提取数据时根节点为空")
            return
        }

        val jobName = extract(root, ID_JOB_NAME, JOB_NAME_SUFFIXES)
        val jobSalary = extract(root, ID_JOB_SALARY, SALARY_SUFFIXES)
        val location = extract(root, ID_LOCATION, LOCATION_SUFFIXES)
        val bossName = extract(root, ID_BOSS_NAME, BOSS_NAME_SUFFIXES)
        val bossTitle = extract(root, ID_BOSS_TITLE, BOSS_TITLE_SUFFIXES)
        val bossLabel = extract(root, ID_BOSS_LABEL, BOSS_LABEL_SUFFIXES)
        val nodeText = collectVisibleText(root)
        val parsed = JobDetailTextParser.parse(nodeText)
        val viewDescription = extract(root, ID_DESCRIPTION, DESCRIPTION_SUFFIXES)
        val description = if (viewDescription.length >= parsed.description.length) {
            viewDescription
        } else {
            parsed.description
        }
        val companyName = extract(root, ID_COMPANY_NAME, COMPANY_SUFFIXES)
            .ifBlank { parsed.company }
        val finalJobName = jobName.ifBlank { parsed.title }
        val finalSalary = jobSalary.ifBlank { parsed.salary }
        val finalLocation = location.ifBlank { parsed.location }
        root.recycle()

        if (finalJobName.isBlank() || companyName.isBlank() || description.length < 30) {
            Log.w(tag, "详情数据不完整 (title=${finalJobName.isNotBlank()}, company=${companyName.isNotBlank()}, jdChars=${description.length}, nodes=${nodeText.size})")
            retryCurrentStep(650L, "详情页已打开，但岗位名称/公司/JD 未提取完整（JD ${description.length} 字）")
            return
        }

        val job = ScrapedRawJob(
            title = finalJobName,
            companyName = companyName,
            salaryText = finalSalary,
            city = finalLocation,
            hrName = bossName,
            hrTitle = bossTitle,
            hrActiveStatus = bossLabel,
            jobDescription = description,
            timestamp = System.currentTimeMillis()
        )

        sendTaskMessage("成功采集【$companyName - $finalJobName】，JD 长度: ${description.length} 字")
        onJobScraped?.invoke(job)
        finishTask()
    }

    /** 优先取 BOSS 应用窗口，避免悬浮层或系统弹窗成为 active root。 */
    private fun getBossRoot(service: AccessibilityService): AccessibilityNodeInfo? {
        val active = service.rootInActiveWindow
        if (active != null && active.packageName?.toString() == "com.hpbr.bosszhipin") return active
        active?.recycle()
        for (window in service.windows) {
            if (window.type != android.view.accessibility.AccessibilityWindowInfo.TYPE_APPLICATION) continue
            val root = window.root ?: continue
            if (root.packageName?.toString() == "com.hpbr.bosszhipin") return root
            root.recycle()
        }
        return null
    }

    /** 先按完整 id 取，再按 id 后缀遍历兜底 */
    private fun extract(root: AccessibilityNodeInfo, fullId: String, suffixes: List<String>): String {
        val direct = safeExtractText(root, fullId)
        if (direct.isNotEmpty()) return direct
        return findFirstTextBySuffix(root, suffixes)
    }

    private fun safeExtractText(root: AccessibilityNodeInfo, viewId: String): String {
        val nodes = root.findAccessibilityNodeInfosByViewId(viewId) ?: return ""
        if (nodes.isEmpty()) return ""
        val text = nodes[0].text?.toString()?.trim() ?: ""
        nodes.forEach { it.recycle() }
        return text
    }

    private fun hasAnyViewId(root: AccessibilityNodeInfo, vararg ids: String): Boolean {
        for (id in ids) {
            val nodes = root.findAccessibilityNodeInfosByViewId(id)
            if (!nodes.isNullOrEmpty()) {
                nodes.forEach { it.recycle() }
                return true
            }
        }
        return false
    }

    private fun containsAnyText(root: AccessibilityNodeInfo, keywords: List<String>): Boolean {
        for (keyword in keywords) {
            val nodes = root.findAccessibilityNodeInfosByText(keyword)
            if (!nodes.isNullOrEmpty()) {
                nodes.forEach { it.recycle() }
                return true
            }
        }
        return false
    }

    /** 收集可见文本节点作为 ID 失效时的页面级解析输入；限制节点数和总字符数。 */
    private fun collectVisibleText(root: AccessibilityNodeInfo): List<String> {
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        val texts = LinkedHashSet<String>()
        queue.add(AccessibilityNodeInfo.obtain(root))
        var visited = 0
        var totalChars = 0
        while (queue.isNotEmpty() && visited < 1200 && totalChars < 24000) {
            val node = queue.removeFirst()
            visited++
            val text = node.text?.toString()?.trim().orEmpty()
            if (text.length >= 2 && texts.add(text)) totalChars += text.length
            val desc = node.contentDescription?.toString()?.trim().orEmpty()
            if (desc.length >= 2 && texts.add(desc)) totalChars += desc.length
            for (index in 0 until node.childCount) {
                val child = node.getChild(index) ?: continue
                queue.add(child)
            }
            node.recycle()
        }
        while (queue.isNotEmpty()) queue.removeFirst().recycle()
        return texts.toList()
    }

    /** 广度优先遍历，匹配 view id 后缀；最多扫描 800 个节点避免卡顿 */
    private fun hasAnyIdSuffix(root: AccessibilityNodeInfo, suffixes: List<String>): Boolean {
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(AccessibilityNodeInfo.obtain(root))
        var visited = 0
        while (queue.isNotEmpty() && visited < 800) {
            val node = queue.removeFirst()
            visited++
            val id = node.viewIdResourceName ?: ""
            val matched = id.isNotEmpty() && suffixes.any { id.endsWith(it) }
            if (matched) {
                node.recycle()
                while (queue.isNotEmpty()) queue.removeFirst().recycle()
                return true
            }
            for (index in 0 until node.childCount) {
                val child = node.getChild(index) ?: continue
                queue.add(child)
            }
            node.recycle()
        }
        while (queue.isNotEmpty()) queue.removeFirst().recycle()
        return false
    }

    /** 广度优先遍历，返回第一个 id 后缀匹配节点的文本 */
    private fun findFirstTextBySuffix(root: AccessibilityNodeInfo, suffixes: List<String>): String {
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(AccessibilityNodeInfo.obtain(root))
        var visited = 0
        while (queue.isNotEmpty() && visited < 800) {
            val node = queue.removeFirst()
            visited++
            val id = node.viewIdResourceName ?: ""
            if (id.isNotEmpty() && suffixes.any { id.endsWith(it) }) {
                val text = node.text?.toString()?.trim().orEmpty()
                if (text.isNotEmpty()) {
                    node.recycle()
                    while (queue.isNotEmpty()) queue.removeFirst().recycle()
                    return text
                }
            }
            for (index in 0 until node.childCount) {
                val child = node.getChild(index) ?: continue
                queue.add(child)
            }
            node.recycle()
        }
        while (queue.isNotEmpty()) queue.removeFirst().recycle()
        return ""
    }

    override fun failedTask(reason: String) {
        super.failedTask(reason)
        onError?.invoke(reason)
    }

    override fun onForceStopped() {
        onError?.invoke("任务被强制终止")
    }
}
