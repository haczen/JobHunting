package com.lulu.agent.ui

import android.animation.ValueAnimator
import android.annotation.SuppressLint
import android.app.Dialog
import android.app.AlertDialog
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Typeface
import android.graphics.Shader
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.util.Log
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.view.Window
import android.view.accessibility.AccessibilityNodeInfo
import android.view.animation.DecelerateInterpolator
import android.view.animation.OvershootInterpolator
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.PopupWindow
import android.widget.RelativeLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.content.res.ResourcesCompat
import androidx.core.view.children
import androidx.core.content.FileProvider
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import com.lulu.agent.LuluApp
import com.lulu.agent.R
import com.lulu.agent.accessibility.BossAccessibilityService
import com.lulu.agent.data.pref.JobType
import com.lulu.agent.dispatcher.contract.DispatcherBroadcasts
import com.lulu.agent.dispatcher.fsm.EngineState
import com.lulu.agent.floating.FloatingHUDService
import com.lulu.agent.ui.dashboard.HistoryRecordActivity
import com.lulu.agent.ui.knowledge.KnowledgeBaseActivity
import com.lulu.agent.ui.resume.ResumeTailorActivity
import com.lulu.agent.ui.settings.ApiKeyConfigActivity
import com.lulu.agent.ui.theme.CyberGlassTheme
import com.lulu.agent.ui.update.AppUpdateChecker
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.util.Calendar

class MainActivity : AppCompatActivity() {

    private val updateTag = "AppUpdate"

    companion object {
        private const val STATE_PENDING_INSTALL_PATH = "pending_update_install_path"
        private const val STATE_AWAITING_INSTALL_PERMISSION = "awaiting_update_install_permission"
        private const val UPDATE_PREFERENCES = "app_update_preferences"
        private const val KEY_LAST_UPDATE_CHECK = "last_check_time_ms"
        private const val UPDATE_CHECK_COOLDOWN_MS = 5 * 60 * 1000L
    }

    private val bossPackage = "com.hpbr.bosszhipin"

    private lateinit var accessibilityBtn: TextView
    private lateinit var overlayBtn: TextView
    private lateinit var statusTextTv: TextView
    private lateinit var percentageTv: TextView
    private lateinit var quotaProgressView: QuotaProgressView
    private lateinit var quotaDetailTv: TextView
    private lateinit var mainActionButton: TextView
    private lateinit var jobTypeSummaryTv: TextView
    private lateinit var fullTimeOption: TextView
    private lateinit var partTimeOption: TextView
    private lateinit var jobTypeSelector: LinearLayout

    private lateinit var chatCountTv: TextView
    private lateinit var replyCountTv: TextView
    private lateinit var deliveryCountTv: TextView
    private lateinit var brokenCountTv: TextView

    private val colorBackground = CyberGlassTheme.background
    private val colorSurface = CyberGlassTheme.surface
    private val colorSurfaceSoft = CyberGlassTheme.surfaceSoft
    private val colorStroke = CyberGlassTheme.border
    private val colorPrimary = CyberGlassTheme.primary
    private val colorPrimaryDark = CyberGlassTheme.primaryStrong
    private val colorPrimarySoft = CyberGlassTheme.primarySoft
    private val colorTextMain = CyberGlassTheme.textMain
    private val colorTextSub = CyberGlassTheme.textSub
    private val colorTextMuted = CyberGlassTheme.textMuted
    private val colorSuccess = CyberGlassTheme.success
    private val colorSuccessSoft = CyberGlassTheme.successSoft
    private val colorWarning = CyberGlassTheme.warning

    private var awaitingInstallPermission = false
    private var pendingInstallFile: File? = null
    private var pendingUpdateRelease: AppUpdateChecker.ReleaseInfo? = null
    private var updateCheckJob: Job? = null
    private var updateDownloadJob: Job? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        pendingInstallFile = savedInstanceState?.getString(STATE_PENDING_INSTALL_PATH)?.let(::File)
        awaitingInstallPermission = savedInstanceState?.getBoolean(STATE_AWAITING_INSTALL_PERMISSION) == true
        supportActionBar?.hide()
        CyberGlassTheme.applySystemBars(this)
        setContentView(buildContentView())
        registerStatusReceiver()
    }

    override fun onResume() {
        super.onResume()
        refreshAllStatus()
        if (awaitingInstallPermission) {
            resumePendingInstallIfAllowed()
        } else {
            checkForUpdatesOnLaunch()
        }
        pendingUpdateRelease?.let { release ->
            pendingUpdateRelease = null
            showUpdateAvailableDialog(release)
        }
    }

    override fun onDestroy() {
        updateDownloadJob?.cancel()
        super.onDestroy()
        unregisterReceiver(statusReceiver)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        pendingInstallFile?.let { outState.putString(STATE_PENDING_INSTALL_PATH, it.absolutePath) }
        outState.putBoolean(STATE_AWAITING_INSTALL_PERMISSION, awaitingInstallPermission)
        super.onSaveInstanceState(outState)
    }

    private fun buildContentView(): View {
        val root = RelativeLayout(this).apply {
            background = CyberGlassTheme.screenBackground(this@MainActivity)
            layoutParams = ViewGroup.LayoutParams(-1, -1)
        }
        root.addView(GlassAmbientView(this), RelativeLayout.LayoutParams(-1, -1))
        val topBar = createTopBar().apply { id = View.generateViewId() }
        root.addView(topBar, RelativeLayout.LayoutParams(-1, -2).apply {
            addRule(RelativeLayout.ALIGN_PARENT_TOP)
        })
        val scrollView = ScrollView(this).apply {
            isVerticalScrollBarEnabled = false
            overScrollMode = View.OVER_SCROLL_NEVER
            isFocusableInTouchMode = true
        }
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp2px(18), dp2px(8), dp2px(18), dp2px(28))
        }
        content.addView(createHeroCard())
        content.addView(createPreparednessCard())
        content.addView(createRunningCard())
        content.addView(createDataDashboardCard())
        scrollView.addView(content)
        root.addView(scrollView, RelativeLayout.LayoutParams(-1, -1).apply {
            addRule(RelativeLayout.BELOW, topBar.id)
            addRule(RelativeLayout.ALIGN_PARENT_BOTTOM)
        })
        root.post {
            scrollView.scrollTo(0, 0)
            if (ValueAnimator.areAnimatorsEnabled()) {
                content.children.forEachIndexed { index, card ->
                    card.alpha = 0f
                    card.translationY = dp2px(9).toFloat()
                    card.animate()
                        .alpha(1f)
                        .translationY(0f)
                        .setStartDelay(index * 45L)
                        .setDuration(300L)
                        .setInterpolator(DecelerateInterpolator())
                        .start()
                }
            }
        }
        return root
    }

    private fun createTopBar(): View {
        return LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp2px(20), dp2px(14), dp2px(20), dp2px(8))
            val brandGroup = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                contentDescription = "职猎求职助手"
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_YES
                layoutParams = LinearLayout.LayoutParams(-2, -2)
                addView(FrameLayout(this@MainActivity).apply {
                    background = glassDrawable(15)
                    elevation = dp2px(3).toFloat()
                    layoutParams = LinearLayout.LayoutParams(dp2px(42), dp2px(42))
                    addView(
                        BrandMarkIconView(this@MainActivity),
                        FrameLayout.LayoutParams(dp2px(25), dp2px(25), Gravity.CENTER)
                    )
                })
                addView(object : TextView(this@MainActivity) {
                    init {
                        text = "职猎"
                        textSize = 25f
                        typeface = ResourcesCompat.getFont(this@MainActivity, R.font.mashan_zheng)
                            ?: Typeface.create("cursive", Typeface.NORMAL)
                        setTextColor(colorPrimary)
                        includeFontPadding = true
                        setShadowLayer(dp2px(1).toFloat(), 0f, dp2px(1).toFloat(), Color.argb(60, 71, 77, 135))
                        layoutParams = LinearLayout.LayoutParams(-2, -2).apply {
                            marginStart = dp2px(8)
                        }
                    }

                    override fun onSizeChanged(width: Int, height: Int, oldWidth: Int, oldHeight: Int) {
                        super.onSizeChanged(width, height, oldWidth, oldHeight)
                        if (width > 0 && height > 0) {
                            paint.shader = LinearGradient(
                                0f,
                                0f,
                                width.toFloat(),
                                height.toFloat(),
                                intArrayOf(
                                    Color.parseColor("#E982A7"),
                                    CyberGlassTheme.primary,
                                    CyberGlassTheme.secondary
                                ),
                                null,
                                Shader.TileMode.CLAMP
                            )
                        }
                    }
                })
            }
            addView(brandGroup)
            addView(View(this@MainActivity), LinearLayout.LayoutParams(0, 1, 1f))
            val menuButton = FrameLayout(this@MainActivity).apply {
                background = glassDrawable(16)
                elevation = dp2px(3).toFloat()
                contentDescription = "打开导航菜单"
                isClickable = true
                isFocusable = true
                layoutParams = LinearLayout.LayoutParams(dp2px(42), dp2px(42))
                addView(
                    HamburgerIconView(this@MainActivity),
                    FrameLayout.LayoutParams(dp2px(22), dp2px(18), Gravity.CENTER)
                )
                setOnClickListener { showNavigationMenu(this) }
                addFloatingTouchFeedback()
            }
            val themeButton = FrameLayout(this@MainActivity).apply {
                background = glassDrawable(15)
                elevation = dp2px(3).toFloat()
                contentDescription = if (CyberGlassTheme.isDarkMode) "切换到日间模式" else "切换到夜间模式"
                isClickable = true
                isFocusable = true
                layoutParams = LinearLayout.LayoutParams(dp2px(42), dp2px(42)).apply {
                    marginEnd = dp2px(7)
                }
                addView(
                    ThemeModeIconView(this@MainActivity),
                    FrameLayout.LayoutParams(dp2px(21), dp2px(21), Gravity.CENTER)
                )
                setOnClickListener {
                    animate().rotationBy(180f).setDuration(220L).start()
                    postDelayed({ CyberGlassTheme.toggle(this@MainActivity) }, 80L)
                }
                addFloatingTouchFeedback()
            }
            addView(themeButton)
            addView(menuButton)
        }
    }

    private fun createHeroCard(): View {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = glassDrawable(26)
            elevation = dp2px(7).toFloat()
            setPadding(dp2px(20), dp2px(20), dp2px(20), dp2px(20))
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                bottomMargin = dp2px(14)
            }
        }
        card.addView(TextView(this).apply {
            text = "为下一站，认真准备"
            textSize = 11f
            letterSpacing = 0.07f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(colorPrimary)
            includeFontPadding = false
        })
        card.addView(TextView(this).apply {
            text = "让每次沟通，\n都更接近理想工作"
            textSize = 24f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(colorTextMain)
            includeFontPadding = false
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                topMargin = dp2px(10)
            }
        })

        val bottomRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                topMargin = dp2px(18)
            }
        }
        val statePill = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = roundedDrawable(CyberGlassTheme.primarySoft, 16, colorStroke)
            setPadding(dp2px(10), dp2px(7), dp2px(12), dp2px(7))
        }
        val dot = View(this).apply {
            background = roundedDrawable(colorSuccess, 10)
            layoutParams = LinearLayout.LayoutParams(dp2px(7), dp2px(7)).apply {
                marginEnd = dp2px(7)
            }
        }
        statusTextTv = TextView(this).apply {
            text = "待命就绪"
            textSize = 12f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(colorTextMain)
            includeFontPadding = false
        }
        statePill.addView(dot)
        statePill.addView(statusTextTv)
        val quota = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.END
            layoutParams = LinearLayout.LayoutParams(0, -2, 1f)
        }
        quota.addView(TextView(this).apply {
            text = "今日配额"
            textSize = 11f
            setTextColor(colorTextSub)
            gravity = Gravity.END
            includeFontPadding = false
        })
        percentageTv = TextView(this).apply {
            text = "0%"
            textSize = 20f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(colorPrimaryDark)
            gravity = Gravity.END
            includeFontPadding = false
            layoutParams = LinearLayout.LayoutParams(-2, -2).apply {
                topMargin = dp2px(3)
            }
        }
        quota.addView(percentageTv)
        bottomRow.addView(statePill)
        bottomRow.addView(quota)
        card.addView(bottomRow)
        quotaProgressView = QuotaProgressView(this).apply {
            layoutParams = LinearLayout.LayoutParams(-1, dp2px(10)).apply {
                topMargin = dp2px(13)
            }
        }
        card.addView(quotaProgressView)
        quotaDetailTv = TextView(this).apply {
            text = "正在读取今日沟通进度"
            textSize = 11f
            setTextColor(colorTextSub)
            includeFontPadding = false
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                topMargin = dp2px(8)
            }
        }
        card.addView(quotaDetailTv)
        return card
    }

    private fun createPreparednessCard(): View {
        val card = createCardContainer()
        addSectionHeader(card, "开始前准备", "选好目标，让每次开场都更合适")
        card.addView(TextView(this).apply {
            text = "沟通话术模式"
            textSize = 13f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(colorTextMain)
            includeFontPadding = false
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                topMargin = dp2px(18)
            }
        })

        jobTypeSelector = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            background = glassDrawable(15)
            setPadding(dp2px(4), dp2px(4), dp2px(4), dp2px(4))
            layoutParams = LinearLayout.LayoutParams(-1, dp2px(58)).apply {
                topMargin = dp2px(9)
            }
        }
        fullTimeOption = createJobTypeOption(JobType.FULL_TIME)
        partTimeOption = createJobTypeOption(JobType.PART_TIME)
        jobTypeSelector.addView(fullTimeOption)
        jobTypeSelector.addView(partTimeOption)
        card.addView(jobTypeSelector)
        jobTypeSummaryTv = TextView(this).apply {
            textSize = 12f
            setTextColor(colorTextSub)
            includeFontPadding = false
            setPadding(dp2px(2), 0, dp2px(2), 0)
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                topMargin = dp2px(9)
                bottomMargin = dp2px(17)
            }
        }
        card.addView(jobTypeSummaryTv)
        card.addView(createDivider())

        val (accessibilityRow, accessibilityAction) = createPermissionRow(
            badge = "A",
            title = "无障碍权限",
            description = "浏览岗位，辅助沟通",
            onAction = { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
        )
        accessibilityBtn = accessibilityAction
        card.addView(accessibilityRow)
        card.addView(createDivider())
        val (overlayRow, overlayAction) = createPermissionRow(
            badge = "F",
            title = "悬浮窗权限",
            description = "随时查看和控制运行",
            onAction = {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                    startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
                }
            }
        )
        overlayBtn = overlayAction
        card.addView(overlayRow)
        return card
    }

    private fun createJobTypeOption(jobType: JobType): TextView {
        return TextView(this).apply {
            text = jobType.displayName
            textSize = 15f
            gravity = Gravity.CENTER
            typeface = Typeface.DEFAULT_BOLD
            includeFontPadding = false
            layoutParams = LinearLayout.LayoutParams(0, -1, 1f)
            setOnClickListener { selectJobType(jobType) }
            addFloatingTouchFeedback()
        }
    }

    private fun createPermissionRow(
        badge: String,
        title: String,
        description: String,
        onAction: () -> Unit
    ): Pair<View, TextView> {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp2px(13), 0, dp2px(13))
        }
        val badgeView = TextView(this).apply {
            text = badge
            textSize = 13f
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            setTextColor(colorPrimary)
            background = roundedDrawable(colorPrimarySoft, 13)
            layoutParams = LinearLayout.LayoutParams(dp2px(36), dp2px(36))
        }
        val textColumn = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, -2, 1f).apply {
                marginStart = dp2px(12)
                marginEnd = dp2px(8)
            }
        }
        textColumn.addView(TextView(this@MainActivity).apply {
            text = title
            textSize = 14f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(colorTextMain)
            includeFontPadding = false
        })
        textColumn.addView(TextView(this@MainActivity).apply {
            text = description
            textSize = 11f
            setTextColor(colorTextSub)
            includeFontPadding = false
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                topMargin = dp2px(4)
            }
        })
        val action = TextView(this).apply {
            text = "去开启"
            textSize = 12f
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            setTextColor(colorPrimary)
            background = roundedDrawable(colorPrimarySoft, 17)
            minHeight = dp2px(44)
            setPadding(dp2px(12), 0, dp2px(12), 0)
            setOnClickListener { onAction() }
            addFloatingTouchFeedback()
        }
        row.addView(badgeView)
        row.addView(textColumn)
        row.addView(action)
        return row to action
    }

    private fun createRunningCard(): View {
        val card = createCardContainer()
        val titleRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        titleRow.addView(TextView(this).apply {
            text = "自动驾驶"
            textSize = 17f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(colorTextMain)
            includeFontPadding = false
            layoutParams = LinearLayout.LayoutParams(0, -2, 1f)
        })
        titleRow.addView(TextView(this).apply {
            text = "准备开始"
            textSize = 12f
            setTextColor(colorTextSub)
            includeFontPadding = false
        })
        card.addView(titleRow)
        mainActionButton = TextView(this).apply {
            text = "开始自动求职"
            textSize = 16f
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            setTextColor(Color.WHITE)
            background = primaryActionDrawable()
            elevation = dp2px(3).toFloat()
            minHeight = dp2px(54)
            setOnClickListener { handleMainActionClick() }
            addFloatingTouchFeedback()
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                topMargin = dp2px(18)
            }
        }
        card.addView(mainActionButton)
        card.addView(TextView(this).apply {
            text = "启动后会先处理未读消息，再巡检推荐岗位"
            textSize = 11f
            setTextColor(colorTextMuted)
            gravity = Gravity.CENTER
            includeFontPadding = false
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                topMargin = dp2px(10)
            }
        })
        return card
    }

    private fun createDataDashboardCard(): View {
        val card = createCardContainer()
        addSectionHeader(card, "今日进展", "持续记录每一次有效沟通")
        val firstRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                topMargin = dp2px(16)
            }
        }
        val secondRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                topMargin = dp2px(10)
            }
        }
        val (chatTile, chatValue) = createDataTile("今日沟通", "0")
        val (replyTile, replyValue) = createDataTile("智能答复", "0")
        val (deliveryTile, deliveryValue) = createDataTile("成功投递", "0")
        val (brokenTile, brokenValue) = createDataTile("安全拦截", "0")
        chatCountTv = chatValue
        replyCountTv = replyValue
        deliveryCountTv = deliveryValue
        brokenCountTv = brokenValue
        firstRow.addView(chatTile)
        firstRow.addView(replyTile)
        secondRow.addView(deliveryTile)
        secondRow.addView(brokenTile)
        card.addView(firstRow)
        card.addView(secondRow)
        return card
    }

    private fun createDataTile(label: String, value: String): Pair<View, TextView> {
        val tile = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp2px(14), dp2px(13), dp2px(14), dp2px(13))
            background = glassDrawable(17)
            layoutParams = LinearLayout.LayoutParams(0, -2, 1f).apply {
                marginEnd = dp2px(5)
            }
        }
        val valueTv = TextView(this).apply {
            text = value
            textSize = 23f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(colorTextMain)
            includeFontPadding = false
        }
        tile.addView(valueTv)
        tile.addView(TextView(this).apply {
            text = label
            textSize = 11f
            setTextColor(colorTextSub)
            includeFontPadding = false
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                topMargin = dp2px(5)
            }
        })
        return tile to valueTv
    }

    private fun createCardContainer(): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = glassDrawable(22)
            elevation = dp2px(7).toFloat()
            setPadding(dp2px(16), dp2px(17), dp2px(16), dp2px(17))
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                bottomMargin = dp2px(14)
            }
        }
    }

    private fun addSectionHeader(container: LinearLayout, title: String, subtitle: String) {
        val titleRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        titleRow.addView(TextView(this).apply {
            text = title
            textSize = 17f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(colorTextMain)
            includeFontPadding = false
            layoutParams = LinearLayout.LayoutParams(0, -2, 1f)
        })
        container.addView(titleRow)
        container.addView(TextView(this).apply {
            text = subtitle
            textSize = 11f
            setTextColor(colorTextSub)
            includeFontPadding = false
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                topMargin = dp2px(5)
            }
        })
    }

    private fun createDivider(): View {
        return View(this).apply {
            setBackgroundColor(colorStroke)
            layoutParams = LinearLayout.LayoutParams(-1, dp2px(1)).apply {
                topMargin = dp2px(2)
            }
        }
    }

    private fun refreshAllStatus() {
        val app = application as LuluApp
        updateButtonStatus(accessibilityBtn, BossAccessibilityService.isConnected())
        val overlayReady = Build.VERSION.SDK_INT < Build.VERSION_CODES.M || Settings.canDrawOverlays(this)
        updateButtonStatus(overlayBtn, overlayReady)
        updateModeUi(app.configRepository.getJobType())
        updateEngineStateUi(app.stateMachine.getCurrentState())
        loadDashboardData(app)
    }

    private fun selectJobType(jobType: JobType) {
        val app = application as LuluApp
        val state = app.stateMachine.getCurrentState()
        if (state.isOperating() || state == EngineState.PAUSED) {
            Toast.makeText(this, "请先暂停或结束当前任务，再切换话术模式", Toast.LENGTH_SHORT).show()
            return
        }
        app.configRepository.setJobType(jobType)
        updateModeUi(jobType)
        if (ValueAnimator.areAnimatorsEnabled()) {
            jobTypeSummaryTv.animate().cancel()
            jobTypeSummaryTv.alpha = 0.4f
            jobTypeSummaryTv.translationY = dp2px(3).toFloat()
            jobTypeSummaryTv.animate()
                .alpha(1f)
                .translationY(0f)
                .setDuration(220L)
                .setInterpolator(DecelerateInterpolator())
                .start()
        }
    }

    private fun updateModeUi(jobType: JobType) {
        if (!::jobTypeSummaryTv.isInitialized) return
        fullTimeOption.background = if (jobType == JobType.FULL_TIME) {
            roundedDrawable(colorPrimarySoft, 12)
        } else {
            roundedDrawable(Color.TRANSPARENT, 12)
        }
        partTimeOption.background = if (jobType == JobType.PART_TIME) {
            roundedDrawable(colorPrimarySoft, 12)
        } else {
            roundedDrawable(Color.TRANSPARENT, 12)
        }
        fullTimeOption.setTextColor(if (jobType == JobType.FULL_TIME) colorPrimary else colorTextSub)
        partTimeOption.setTextColor(if (jobType == JobType.PART_TIME) colorPrimary else colorTextSub)
        fullTimeOption.isSelected = jobType == JobType.FULL_TIME
        partTimeOption.isSelected = jobType == JobType.PART_TIME
        jobTypeSummaryTv.text = when (jobType) {
            JobType.FULL_TIME -> "长期发展 · 重点聊岗位契合、薪资福利与到岗安排"
            JobType.PART_TIME -> "灵活合作 · 重点聊可用时间、项目交付与报酬结算"
        }
    }

    private fun updateButtonStatus(button: TextView, ready: Boolean) {
        button.text = if (ready) "已就绪" else "去开启"
        button.setTextColor(if (ready) colorSuccess else colorPrimary)
        button.background = roundedDrawable(if (ready) colorSuccessSoft else colorPrimarySoft, 17)
        button.isEnabled = !ready
    }

    private fun updateEngineStateUi(state: EngineState) {
        statusTextTv.text = when {
            state == EngineState.IDLE -> "待命就绪"
            state == EngineState.PAUSED -> "已暂停"
            else -> state.title
        }
        val statusColor = runCatching { Color.parseColor(state.indicatorColorHex) }.getOrDefault(colorPrimary)
        statusTextTv.setTextColor(if (state == EngineState.IDLE) colorTextMain else statusColor)
        if (state == EngineState.PAUSED) {
            mainActionButton.text = "继续自动求职"
            mainActionButton.background = roundedDrawable(colorWarning, 17)
        } else if (state.isOperating()) {
            mainActionButton.text = "暂停自动求职"
            mainActionButton.background = roundedDrawable(colorWarning, 17)
        } else {
            mainActionButton.text = "开始自动求职"
            mainActionButton.background = primaryActionDrawable()
        }
        val canEditMode = state == EngineState.IDLE || state == EngineState.EMERGENCY_STOP
        jobTypeSelector.isEnabled = canEditMode
        fullTimeOption.isEnabled = canEditMode
        partTimeOption.isEnabled = canEditMode
        jobTypeSelector.alpha = if (canEditMode) 1f else 0.58f
    }

    private fun loadDashboardData(app: LuluApp) {
        lifecycleScope.launch {
            val (todayChat, todayReplied, todayApplied, todayBroken) = withContext(Dispatchers.IO) {
                val calendar = Calendar.getInstance().apply {
                    set(Calendar.HOUR_OF_DAY, 0)
                    set(Calendar.MINUTE, 0)
                    set(Calendar.SECOND, 0)
                    set(Calendar.MILLISECOND, 0)
                }
                val start = calendar.timeInMillis
                val end = System.currentTimeMillis()
                listOf(
                    app.database.jobDao().getCommunicatedCountBetween(start, end),
                    app.database.chatMessageDao().getRepliedCountBetween(start, end),
                    app.database.jobDao().getDeliveredCountBetween(start, end),
                    app.database.jobDao().getCircuitBrokenCountBetween(start, end)
                )
            }
            chatCountTv.text = todayChat.toString()
            replyCountTv.text = todayReplied.toString()
            deliveryCountTv.text = todayApplied.toString()
            brokenCountTv.text = todayBroken.toString()
            val maxCount = app.configRepository.getMaxDailyGreetings()
            val progress = if (maxCount > 0) (todayChat.toFloat() / maxCount).coerceIn(0f, 1f) else 0f
            val percent = (progress * 100).toInt()
            percentageTv.text = "$percent%"
            quotaDetailTv.text = if (maxCount > 0) {
                "已沟通 $todayChat / $maxCount · ${if (progress >= 1f) "今日配额已用完" else "按今日沟通数计算"}"
            } else {
                "已沟通 $todayChat · 今日配额未设置"
            }
            quotaProgressView.contentDescription = "今日配额：${quotaDetailTv.text}，$percent%"
            quotaProgressView.setProgress(progress)
        }
    }

    private fun handleMainActionClick() {
        val app = application as LuluApp
        val currentState = app.stateMachine.getCurrentState()
        if (currentState.isOperating()) {
            app.taskDispatcher.pause()
            updateEngineStateUi(EngineState.PAUSED)
            return
        }
        if (currentState == EngineState.PAUSED) {
            app.taskDispatcher.resume()
            updateEngineStateUi(EngineState.CHECKING_INBOX)
            return
        }
        if (!BossAccessibilityService.isConnected()) {
            Toast.makeText(this, "请先开启无障碍权限", Toast.LENGTH_SHORT).show()
            startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
            return
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M && !Settings.canDrawOverlays(this)) {
            Toast.makeText(this, "请先开启悬浮窗权限", Toast.LENGTH_SHORT).show()
            startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
            return
        }
        if (!app.configRepository.hasValidApiKey()) {
            Toast.makeText(this, "请先在设置中完成模型 API 配置", Toast.LENGTH_LONG).show()
            showSettingsDialog()
            return
        }
        packageManager.getLaunchIntentForPackage(bossPackage)?.let { bossIntent ->
            bossIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED)
            startActivity(bossIntent)
        } ?: run {
            Toast.makeText(this, "未检测到 Boss 直聘安装", Toast.LENGTH_SHORT).show()
            return
        }
        FloatingHUDService.startService(this)
        app.taskDispatcher.start(warmUpDelayMs = 4000L, jobType = app.configRepository.getJobType())
        updateEngineStateUi(EngineState.CHECKING_INBOX)
        Toast.makeText(this, "已启动${app.configRepository.getJobType().displayName}沟通模式", Toast.LENGTH_SHORT).show()
    }

    private fun showSettingsDialog() {
        val dialog = Dialog(this)
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedDrawable(colorSurface, 26)
            setPadding(dp2px(20), dp2px(10), dp2px(20), dp2px(24))
        }
        container.addView(View(this).apply {
            background = roundedDrawable(colorStroke, 4)
            layoutParams = LinearLayout.LayoutParams(dp2px(38), dp2px(4)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                bottomMargin = dp2px(18)
            }
        })
        val titleRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        titleRow.addView(TextView(this@MainActivity).apply {
            text = "个人基地"
            textSize = 22f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(colorTextMain)
            includeFontPadding = false
            layoutParams = LinearLayout.LayoutParams(0, -2, 1f)
        })
        titleRow.addView(TextView(this).apply {
            text = "完成"
            textSize = 14f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(colorPrimary)
            gravity = Gravity.CENTER
            minWidth = dp2px(48)
            minHeight = dp2px(44)
            setOnClickListener { dialog.dismiss() }
            addFloatingTouchFeedback()
        })
        container.addView(titleRow)
        container.addView(TextView(this).apply {
            text = "管理你的简历、求职资料与偏好"
            textSize = 12f
            setTextColor(colorTextSub)
            includeFontPadding = false
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                topMargin = dp2px(6)
                bottomMargin = dp2px(16)
            }
        })

        fun addSetting(title: String, subtitle: String, action: () -> Unit) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = roundedDrawable(colorSurfaceSoft, 16, colorStroke)
                setPadding(dp2px(14), dp2px(12), dp2px(12), dp2px(12))
                layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                    bottomMargin = dp2px(9)
                }
                setOnClickListener {
                    dialog.dismiss()
                    action()
                }
                addFloatingTouchFeedback()
            }
            val textColumn = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, -2, 1f)
            }
            textColumn.addView(TextView(this@MainActivity).apply {
                text = title
                textSize = 14f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(colorTextMain)
                includeFontPadding = false
            })
            textColumn.addView(TextView(this@MainActivity).apply {
                text = subtitle
                textSize = 11f
                setTextColor(colorTextSub)
                includeFontPadding = false
                layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                    topMargin = dp2px(4)
                }
            })
            row.addView(textColumn)
            row.addView(TextView(this@MainActivity).apply {
                text = "›"
                textSize = 24f
                setTextColor(colorTextMuted)
                includeFontPadding = false
            })
            container.addView(row)
        }
        addSetting("模型 API 配置", "连接模型并选择协议") {
            startActivity(Intent(this, ApiKeyConfigActivity::class.java))
        }
        addSetting("契合度阈值", "当前 ${com.lulu.agent.data.pref.AppSettings.getInstance(this).getMatchThreshold()} 分") {
            showMatchThresholdDialog()
        }
        addSetting("个人知识库", "统一管理个人背景、项目经历与求职素材") {
            startActivity(Intent(this, KnowledgeBaseActivity::class.java))
        }
        addSetting("岗位定制简历", "为目标岗位生成定制版本") {
            startActivity(Intent(this, ResumeTailorActivity::class.java))
        }
        addSetting("电池优化", "减少后台运行被系统暂停") {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                try {
                    startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                        data = Uri.parse("package:$packageName")
                    })
                } catch (_: Exception) {
                    startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
                }
            }
        }
        addSetting("检查应用更新", "检查并安装最新稳定版") {
            checkForUpdatesOnLaunch(force = true)
        }
        dialog.setContentView(container)
        dialog.window?.setBackgroundDrawableResource(android.R.color.transparent)
        dialog.show()
        dialog.window?.setLayout(-1, ViewGroup.LayoutParams.WRAP_CONTENT)
        dialog.window?.setGravity(Gravity.BOTTOM)
        dialog.window?.attributes?.let { attributes ->
            attributes.dimAmount = 0.25f
            dialog.window?.attributes = attributes
        }
        animateSurfaceEntrance(container)
    }

    private fun showNavigationMenu(anchor: View) {
        val menu = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = glassDrawable(20)
            elevation = dp2px(18).toFloat()
            setPadding(dp2px(8), dp2px(8), dp2px(8), dp2px(8))
        }
        val popup = PopupWindow(
            menu,
            dp2px(236),
            ViewGroup.LayoutParams.WRAP_CONTENT,
            true
        ).apply {
            setBackgroundDrawable(android.graphics.drawable.ColorDrawable(Color.TRANSPARENT))
            isOutsideTouchable = true
            elevation = dp2px(18).toFloat()
        }

        fun addMenuItem(title: String, subtitle: String, selected: Boolean = false, action: () -> Unit) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = roundedDrawable(if (selected) colorPrimarySoft else Color.TRANSPARENT, 14)
                setPadding(dp2px(14), dp2px(12), dp2px(14), dp2px(12))
                isClickable = true
                isFocusable = true
                setOnClickListener {
                    popup.dismiss()
                    action()
                }
                addFloatingTouchFeedback()
            }
            row.addView(TextView(this@MainActivity).apply {
                text = title
                textSize = 14f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(if (selected) colorPrimaryDark else colorTextMain)
                includeFontPadding = false
            })
            row.addView(TextView(this@MainActivity).apply {
                text = subtitle
                textSize = 11f
                setTextColor(colorTextSub)
                includeFontPadding = false
                layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                    topMargin = dp2px(4)
                }
            })
            menu.addView(row, LinearLayout.LayoutParams(-1, -2))
        }

        addMenuItem("首页", "岗位模式与运行状态", selected = true) {}
        addMenuItem("记录", "查看沟通与投递进展") {
            startActivity(Intent(this, HistoryRecordActivity::class.java))
        }
        addMenuItem("个人基地", "简历、知识库与求职偏好") {
            showSettingsDialog()
        }
        popup.showAsDropDown(anchor, 0, dp2px(8), Gravity.END)
        animateSurfaceEntrance(menu)
    }

    private fun showMatchThresholdDialog() {
        val settings = com.lulu.agent.data.pref.AppSettings.getInstance(this)
        val input = android.widget.EditText(this).apply {
            setText(settings.getMatchThreshold().toString())
            inputType = android.text.InputType.TYPE_CLASS_NUMBER
            setSelectAllOnFocus(true)
            setPadding(dp2px(12), dp2px(12), dp2px(12), dp2px(12))
        }
        android.app.AlertDialog.Builder(this)
            .setTitle("契合度阈值")
            .setMessage("达到该分数的岗位才会进入主动沟通。范围 0-100。")
            .setView(input)
            .setNegativeButton("取消", null)
            .setPositiveButton("保存") { _, _ ->
                val value = input.text.toString().trim().toIntOrNull()
                if (value == null || value !in 0..100) {
                    Toast.makeText(this, "请输入 0-100 的整数", Toast.LENGTH_SHORT).show()
                } else {
                    settings.setMatchThreshold(value)
                    Toast.makeText(this, "已保存：$value 分", Toast.LENGTH_SHORT).show()
                }
            }
            .show()
    }

    /** Launch-time check is silent unless a newer stable APK is available. */
    private fun checkForUpdatesOnLaunch(force: Boolean = false) {
        if (updateCheckJob?.isActive == true) return
        val preferences = getSharedPreferences(UPDATE_PREFERENCES, MODE_PRIVATE)
        val now = System.currentTimeMillis()
        val lastCheck = preferences.getLong(KEY_LAST_UPDATE_CHECK, 0L)
        if (!force && now - lastCheck < UPDATE_CHECK_COOLDOWN_MS) return
        preferences.edit().putLong(KEY_LAST_UPDATE_CHECK, now).apply()
        updateCheckJob = lifecycleScope.launch {
            try {
                Log.i(updateTag, "Checking latest GitHub Release (force=$force)")
                val latest = withContext(Dispatchers.IO) { AppUpdateChecker.fetchLatestRelease() }
                val currentVersion = packageManager.getPackageInfo(packageName, 0).versionName.orEmpty()
                val comparison = AppUpdateChecker.compareVersions(latest.version, currentVersion)
                Log.i(updateTag, "Installed=$currentVersion latest=${latest.version} comparison=$comparison")
                if (comparison > 0) {
                    showUpdateAvailableDialog(latest)
                } else if (force && !isFinishing) {
                    Toast.makeText(this@MainActivity, "当前已是最新版本（$currentVersion）", Toast.LENGTH_SHORT).show()
                }
            } catch (error: Exception) {
                if (error is CancellationException) throw error
                Log.w(updateTag, "Update check failed: ${error.message}", error)
                if (!force) preferences.edit().remove(KEY_LAST_UPDATE_CHECK).apply()
                if (force && !isFinishing && lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) {
                    Toast.makeText(this@MainActivity, "检查更新失败，请稍后重试", Toast.LENGTH_SHORT).show()
                }
            }
        }
    }

    private fun showUpdateAvailableDialog(release: AppUpdateChecker.ReleaseInfo) {
        if (isFinishing || isDestroyed) return
        if (!lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) {
            pendingUpdateRelease = release
            return
        }
        val notes = release.releaseNotes.trim().take(900).ifBlank { "包含体验改进与问题修复。" }
        AlertDialog.Builder(this)
            .setTitle("发现新版本 ${release.version}")
            .setMessage("当前版本：${packageManager.getPackageInfo(packageName, 0).versionName}\n\n更新内容：\n$notes\n\n现在下载并安装吗？")
            .setNegativeButton("稍后") { _, _ -> }
            .setPositiveButton("下载并安装") { _, _ -> downloadAndInstallUpdate(release) }
            .show()
    }

    private fun downloadAndInstallUpdate(release: AppUpdateChecker.ReleaseInfo) {
        if (updateDownloadJob?.isActive == true) return

        val progressContent = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp2px(24), dp2px(8), dp2px(24), dp2px(8))
        }
        val progressText = TextView(this).apply {
            text = "正在连接更新服务器…"
            textSize = 14f
            setTextColor(colorTextMain)
        }
        val progressBar = android.widget.ProgressBar(
            this,
            null,
            android.R.attr.progressBarStyleHorizontal
        ).apply {
            max = 100
            progress = 0
            isIndeterminate = true
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                dp2px(8)
            ).apply { topMargin = dp2px(14) }
        }
        progressContent.addView(progressText)
        progressContent.addView(progressBar)

        val progressDialog = AlertDialog.Builder(this)
            .setTitle("下载 JobHunter ${release.version}")
            .setView(progressContent)
            .setNegativeButton("取消下载", null)
            .create()
        progressDialog.setOnShowListener {
            progressDialog.getButton(AlertDialog.BUTTON_NEGATIVE).setOnClickListener {
                updateDownloadJob?.cancel()
                progressDialog.dismiss()
            }
        }
        progressDialog.setOnCancelListener { updateDownloadJob?.cancel() }
        progressDialog.setCanceledOnTouchOutside(false)
        progressDialog.show()

        updateDownloadJob = lifecycleScope.launch {
            val ownerJob = currentCoroutineContext()[Job]
            try {
                val destination = File(cacheDir, "updates/jobhunter-v${release.version}.apk")
                val downloaded = withContext(Dispatchers.IO) {
                    AppUpdateChecker.downloadApk(release, destination) { percent ->
                        ownerJob?.ensureActive()
                        runOnUiThread {
                            if (progressDialog.isShowing) {
                                progressBar.isIndeterminate = false
                                progressBar.progress = percent
                                progressText.text = if (percent == 100) "校验安装包…" else "正在下载… $percent%"
                            }
                        }
                    }
                }
                if (progressDialog.isShowing) progressDialog.dismiss()
                if (!isFinishing && !isDestroyed) startInstallOrRequestPermission(downloaded)
            } catch (cancelled: CancellationException) {
                if (progressDialog.isShowing) progressDialog.dismiss()
                throw cancelled
            } catch (error: Exception) {
                if (progressDialog.isShowing) progressDialog.dismiss()
                if (!isFinishing && !isDestroyed) {
                    AlertDialog.Builder(this@MainActivity)
                        .setTitle("更新下载失败")
                        .setMessage(error.message ?: "网络连接中断或安装包校验失败。")
                        .setPositiveButton("知道了", null)
                        .show()
                }
            }
        }
    }

    private fun startInstallOrRequestPermission(apkFile: File) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !packageManager.canRequestPackageInstalls()) {
            pendingInstallFile = apkFile
            awaitingInstallPermission = true
            showInstallPermissionDialog()
            return
        }
        launchPackageInstaller(apkFile)
    }

    private fun showInstallPermissionDialog() {
        if (isFinishing || isDestroyed || pendingInstallFile?.isFile != true) return
        AlertDialog.Builder(this)
            .setTitle("允许安装更新")
            .setMessage("Android 需要允许 JobHunter 安装本次下载的更新。开启后会继续进入系统安装确认页。")
            .setNegativeButton("稍后") { _, _ ->
                awaitingInstallPermission = false
                pendingInstallFile = null
            }
            .setPositiveButton("前往开启") { _, _ ->
                awaitingInstallPermission = true
                try {
                    startActivity(
                        Intent(
                            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:$packageName")
                        )
                    )
                } catch (error: Exception) {
                    awaitingInstallPermission = false
                    Toast.makeText(this, "无法打开安装权限设置", Toast.LENGTH_LONG).show()
                }
            }
            .show()
    }

    private fun resumePendingInstallIfAllowed() {
        if (!awaitingInstallPermission) return
        awaitingInstallPermission = false
        val file = pendingInstallFile
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && packageManager.canRequestPackageInstalls()) {
            pendingInstallFile = null
            if (file != null && file.isFile) launchPackageInstaller(file)
        } else {
            pendingInstallFile = file?.takeIf { it.isFile }
            if (pendingInstallFile != null) showInstallPermissionDialog()
        }
    }

    private fun launchPackageInstaller(apkFile: File) {
        try {
            val apkUri = FileProvider.getUriForFile(this, "$packageName.fileprovider", apkFile)
            val installIntent = Intent(Intent.ACTION_INSTALL_PACKAGE).apply {
                setDataAndType(apkUri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            startActivity(installIntent)
        } catch (error: Exception) {
            pendingInstallFile = apkFile.takeIf { it.isFile }
            AlertDialog.Builder(this)
                .setTitle("无法打开安装器")
                .setMessage(error.message ?: "请在下载目录中手动安装更新包。")
                .setNegativeButton("稍后", null)
                .setPositiveButton("重试安装") { _, _ ->
                    pendingInstallFile?.let(::launchPackageInstaller)
                }
                .show()
        }
    }

    private val statusReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            if (intent?.action != DispatcherBroadcasts.ACTION_ENGINE_STATE_CHANGED) return
            val stateName = intent.getStringExtra(DispatcherBroadcasts.EXTRA_NEW_STATE) ?: return
            runCatching {
                updateEngineStateUi(EngineState.valueOf(stateName))
                loadDashboardData(application as LuluApp)
            }
        }
    }

    private fun registerStatusReceiver() {
        ContextCompat.registerReceiver(
            this,
            statusReceiver,
            IntentFilter(DispatcherBroadcasts.ACTION_ENGINE_STATE_CHANGED),
            ContextCompat.RECEIVER_NOT_EXPORTED
        )
    }

    private fun roundedDrawable(fillColor: Int, radiusDp: Int, strokeColor: Int? = null): GradientDrawable {
        return GradientDrawable().apply {
            shape = GradientDrawable.RECTANGLE
            cornerRadius = dp2px(radiusDp).toFloat()
            setColor(fillColor)
            strokeColor?.let { setStroke(dp2px(1), it) }
        }
    }

    private fun glassDrawable(radiusDp: Int): GradientDrawable {
        return CyberGlassTheme.glassPanel(this, radiusDp)
    }

    private fun primaryActionDrawable(): GradientDrawable {
        return CyberGlassTheme.primaryButton(this, 17)
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun View.addFloatingTouchFeedback() {
        val restingElevation = elevation
        var pressed = false
        fun release() {
            if (!pressed) return
            pressed = false
            animate().cancel()
            if (ValueAnimator.areAnimatorsEnabled()) {
                animate()
                    .scaleX(1f)
                    .scaleY(1f)
                    .translationY(0f)
                    .translationZ(0f)
                    .setStartDelay(0L)
                    .setDuration(260L)
                    .setInterpolator(OvershootInterpolator(1.5f))
                    .start()
            } else {
                scaleX = 1f
                scaleY = 1f
                translationY = 0f
                translationZ = 0f
            }
        }
        setOnTouchListener { _, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    if (isEnabled && ValueAnimator.areAnimatorsEnabled()) {
                        pressed = true
                        animate().cancel()
                        animate()
                            .scaleX(0.975f)
                            .scaleY(0.975f)
                            .translationY(-dp2px(2).toFloat())
                            .translationZ(if (restingElevation > 0f) dp2px(3).toFloat() else 0f)
                            .setStartDelay(0L)
                            .setDuration(110L)
                            .setInterpolator(DecelerateInterpolator())
                            .start()
                    }
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> release()
                MotionEvent.ACTION_MOVE -> {
                    if (event.x < 0 || event.y < 0 || event.x > width || event.y > height) release()
                }
            }
            false
        }
    }

    private fun animateSurfaceEntrance(surface: View) {
        if (!ValueAnimator.areAnimatorsEnabled()) return
        surface.alpha = 0f
        surface.translationY = dp2px(8).toFloat()
        surface.animate()
            .alpha(1f)
            .translationY(0f)
            .setDuration(220L)
            .setInterpolator(DecelerateInterpolator())
            .start()
    }

    private fun dp2px(dp: Int): Int {
        return (dp * resources.displayMetrics.density + 0.5f).toInt()
    }

    private inner class QuotaProgressView(context: Context) : View(context) {
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
        private val track = RectF()
        private val fill = RectF()
        private var gradient: LinearGradient? = null
        private var displayedProgress = 0f
        private var targetProgress = 0f
        private var progressAnimator: ValueAnimator? = null

        init {
            importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_YES
        }

        fun setProgress(progress: Float) {
            val nextProgress = if (progress.isFinite()) progress.coerceIn(0f, 1f) else 0f
            if (nextProgress == targetProgress) return
            progressAnimator?.cancel()
            targetProgress = nextProgress
            if (!ValueAnimator.areAnimatorsEnabled() || !isAttachedToWindow) {
                displayedProgress = nextProgress
                invalidate()
                return
            }
            progressAnimator = ValueAnimator.ofFloat(displayedProgress, nextProgress).apply {
                duration = 550L
                interpolator = DecelerateInterpolator()
                addUpdateListener { animation ->
                    displayedProgress = animation.animatedValue as Float
                    invalidate()
                }
                start()
            }
        }

        override fun onSizeChanged(width: Int, height: Int, oldWidth: Int, oldHeight: Int) {
            super.onSizeChanged(width, height, oldWidth, oldHeight)
            if (width > 0) {
                gradient = LinearGradient(
                    0f, 0f, width.toFloat(), 0f,
                    intArrayOf(colorPrimary, Color.parseColor("#6A9BFF"), CyberGlassTheme.secondary),
                    null, Shader.TileMode.CLAMP
                )
            }
        }

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            val inset = resources.displayMetrics.density * 0.5f
            val radius = height / 2f
            track.set(inset, inset, width - inset, height - inset)
            paint.shader = null
            paint.style = Paint.Style.FILL
            paint.color = CyberGlassTheme.progressTrack
            canvas.drawRoundRect(track, radius, radius, paint)
            paint.style = Paint.Style.STROKE
            paint.strokeWidth = inset * 2
            paint.color = CyberGlassTheme.progressBorder
            canvas.drawRoundRect(track, radius, radius, paint)
            paint.style = Paint.Style.FILL
            if (displayedProgress > 0f) {
                fill.set(track.left, track.top, track.left + track.width() * displayedProgress, track.bottom)
                paint.shader = gradient
                canvas.drawRoundRect(fill, radius, radius, paint)
                paint.shader = null
            }
        }

        override fun onInitializeAccessibilityNodeInfo(info: AccessibilityNodeInfo) {
            super.onInitializeAccessibilityNodeInfo(info)
            info.className = android.widget.ProgressBar::class.java.name
            info.rangeInfo = AccessibilityNodeInfo.RangeInfo.obtain(
                AccessibilityNodeInfo.RangeInfo.RANGE_TYPE_FLOAT, 0f, 1f, targetProgress
            )
        }

        override fun onDetachedFromWindow() {
            progressAnimator?.cancel()
            progressAnimator = null
            displayedProgress = targetProgress
            super.onDetachedFromWindow()
        }
    }

    private inner class GlassAmbientView(context: Context) : View(context) {
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG)

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            drawGlow(canvas, width * 0.96f, height * 0.12f, width * 0.58f, CyberGlassTheme.withAlpha(CyberGlassTheme.primary, if (CyberGlassTheme.isDarkMode) 22 else 15))
            drawGlow(canvas, width * 0.05f, height * 0.55f, width * 0.72f, CyberGlassTheme.withAlpha(CyberGlassTheme.secondary, if (CyberGlassTheme.isDarkMode) 18 else 12))
            drawGlow(canvas, width * 0.9f, height * 0.84f, width * 0.52f, CyberGlassTheme.withAlpha(CyberGlassTheme.info, if (CyberGlassTheme.isDarkMode) 16 else 10))
        }

        private fun drawGlow(canvas: Canvas, centerX: Float, centerY: Float, radius: Float, color: Int) {
            paint.shader = RadialGradient(
                centerX,
                centerY,
                radius,
                color,
                Color.TRANSPARENT,
                Shader.TileMode.CLAMP
            )
            canvas.drawCircle(centerX, centerY, radius, paint)
            paint.shader = null
        }
    }

    private inner class BrandMarkIconView(context: Context) : View(context) {
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = 1.8f
            strokeCap = Paint.Cap.ROUND
            strokeJoin = Paint.Join.ROUND
        }

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            paint.style = Paint.Style.STROKE
            val widthScale = width / 26f
            val heightScale = height / 26f
            val saveCount = canvas.save()
            canvas.scale(widthScale, heightScale)
            paint.shader = LinearGradient(
                4f,
                4f,
                22f,
                22f,
                intArrayOf(CyberGlassTheme.primary, CyberGlassTheme.secondary),
                null,
                Shader.TileMode.CLAMP
            )
            canvas.drawCircle(13f, 13f, 9f, paint)
            val route = android.graphics.Path().apply {
                moveTo(8f, 17f)
                lineTo(17f, 8f)
                moveTo(11f, 8f)
                lineTo(17f, 8f)
                lineTo(17f, 14f)
            }
            canvas.drawPath(route, paint)
            paint.style = Paint.Style.FILL
            canvas.drawCircle(8f, 17f, 1.7f, paint)
            paint.style = Paint.Style.STROKE
            paint.shader = null
            canvas.restoreToCount(saveCount)
        }
    }

    private inner class HamburgerIconView(context: Context) : View(context) {
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = colorTextMain
            strokeWidth = dp2px(2).toFloat()
            strokeCap = Paint.Cap.ROUND
        }

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            val left = dp2px(2).toFloat()
            val right = width - dp2px(2).toFloat()
            val middle = height / 2f
            canvas.drawLine(left, dp2px(3).toFloat(), right, dp2px(3).toFloat(), paint)
            canvas.drawLine(left, middle, right, middle, paint)
            canvas.drawLine(left, height - dp2px(3).toFloat(), right, height - dp2px(3).toFloat(), paint)
        }
    }

    private inner class ThemeModeIconView(context: Context) : View(context) {
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = colorPrimary
            strokeWidth = dp2px(2).toFloat()
            strokeCap = Paint.Cap.ROUND
            style = Paint.Style.STROKE
        }

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            val centerX = width / 2f
            val centerY = height / 2f
            if (CyberGlassTheme.isDarkMode) {
                val crescent = android.graphics.Path().apply {
                    moveTo(centerX + dp2px(3), centerY - dp2px(8))
                    cubicTo(centerX - dp2px(7), centerY - dp2px(6), centerX - dp2px(7), centerY + dp2px(6), centerX + dp2px(3), centerY + dp2px(8))
                    cubicTo(centerX - dp2px(1), centerY + dp2px(4), centerX - dp2px(1), centerY - dp2px(4), centerX + dp2px(3), centerY - dp2px(8))
                    close()
                }
                paint.style = Paint.Style.FILL
                canvas.drawPath(crescent, paint)
                paint.style = Paint.Style.STROKE
            } else {
                canvas.drawCircle(centerX, centerY, dp2px(4).toFloat(), paint)
                for (ray in 0 until 8) {
                    val angle = Math.toRadians(ray * 45.0)
                    val startRadius = dp2px(7).toFloat()
                    val endRadius = dp2px(9).toFloat()
                    canvas.drawLine(
                        centerX + kotlin.math.cos(angle).toFloat() * startRadius,
                        centerY + kotlin.math.sin(angle).toFloat() * startRadius,
                        centerX + kotlin.math.cos(angle).toFloat() * endRadius,
                        centerY + kotlin.math.sin(angle).toFloat() * endRadius,
                        paint
                    )
                }
            }
        }
    }
}
