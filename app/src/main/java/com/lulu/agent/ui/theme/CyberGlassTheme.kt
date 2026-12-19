package com.lulu.agent.ui.theme

import android.app.Activity
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorFilter
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.RadialGradient
import android.graphics.Shader
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.animation.ValueAnimator
import android.view.MotionEvent
import android.view.View
import android.view.animation.DecelerateInterpolator
import android.view.animation.OvershootInterpolator
import androidx.appcompat.app.AppCompatDelegate

object CyberGlassTheme {
    private const val PREFERENCES = "appearance_preferences"
    private const val KEY_DARK_MODE = "dark_mode"

    var isDarkMode = false
        private set

    val background get() = color("#F4F6FB", "#141A27")
    val surface get() = color("#FFFFFF", "#202838")
    val surfaceSoft get() = color("#F8F9FC", "#252F40")
    val insetSurface get() = color("#EFF2F8", "#1A2332")
    val border get() = color("#DCE2ED", "#384458")
    val primary get() = color("#6575CE", "#A7B5F5")
    val primaryStrong get() = color("#5365BF", "#BBC5FF")
    val primarySoft get() = color("#E9ECFA", "#303B56")
    val secondary get() = color("#9274C9", "#C3A9F3")
    val secondarySoft get() = color("#F0EAF8", "#3A304D")
    val textMain get() = color("#22283A", "#F0F2F8")
    val textSub get() = color("#5E6679", "#C4CAD7")
    val textMuted get() = color("#858EA1", "#969FB1")
    val success get() = color("#28846A", "#78D2B0")
    val successSoft get() = color("#E5F3ED", "#263F3A")
    val warning get() = color("#A76D1E", "#F0C47E")
    val warningSoft get() = color("#FFF1DB", "#423827")
    val error get() = color("#BF5264", "#F09AA9")
    val errorSoft get() = color("#FAE9EC", "#47303A")
    val info get() = color("#5276B2", "#A4BDEB")
    val infoSoft get() = color("#E8EFFA", "#2F3C53")
    val progressTrack get() = color("#E6EAF2", "#30394A")
    val progressBorder get() = color("#D4DBE7", "#424D61")

    fun initialize(context: Context) {
        isDarkMode = context.applicationContext
            .getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
            .getBoolean(KEY_DARK_MODE, false)
        applyNightMode()
    }

    fun toggle(activity: Activity) {
        isDarkMode = !isDarkMode
        activity.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
            .edit()
            .putBoolean(KEY_DARK_MODE, isDarkMode)
            .apply()
        applyNightMode()
    }

    fun applySystemBars(activity: Activity) {
        activity.window.statusBarColor = surfaceSoft
        activity.window.navigationBarColor = background
        activity.window.decorView.systemUiVisibility = if (isDarkMode) {
            0
        } else {
            View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            activity.window.isStatusBarContrastEnforced = false
            activity.window.isNavigationBarContrastEnforced = false
        }
    }

    fun screenBackground(context: Context): Drawable = CyberBackdropDrawable(isDarkMode)

    fun glassPanel(context: Context, radiusDp: Int, accent: Int = primary): GradientDrawable {
        return GradientDrawable(
            GradientDrawable.Orientation.TL_BR,
            if (isDarkMode) {
                intArrayOf(Color.argb(242, 40, 50, 68), Color.argb(238, 29, 37, 53))
            } else {
                intArrayOf(Color.argb(246, 255, 255, 255), Color.argb(232, 239, 243, 250))
            }
        ).apply {
            cornerRadius = dp(context, radiusDp).toFloat()
            setStroke(dp(context, 1), withAlpha(accent, if (isDarkMode) 96 else 76))
        }
    }

    fun inputSurface(context: Context, radiusDp: Int): GradientDrawable {
        return GradientDrawable(
            GradientDrawable.Orientation.TL_BR,
            if (isDarkMode) {
                intArrayOf(Color.parseColor("#252F40"), Color.parseColor("#1B2433"))
            } else {
                intArrayOf(Color.parseColor("#FFFFFF"), Color.parseColor("#F1F4F9"))
            }
        ).apply {
            cornerRadius = dp(context, radiusDp).toFloat()
            setStroke(dp(context, 1), border)
        }
    }

    fun pill(context: Context, fill: Int, accent: Int = primary): GradientDrawable {
        return GradientDrawable().apply {
            cornerRadius = dp(context, 100).toFloat()
            setColor(fill)
            setStroke(dp(context, 1), withAlpha(accent, 82))
        }
    }

    fun primaryButton(context: Context, radiusDp: Int): GradientDrawable {
        return GradientDrawable(
            GradientDrawable.Orientation.TL_BR,
            if (isDarkMode) {
                intArrayOf(Color.parseColor("#7084DA"), Color.parseColor("#8A79CF"))
            } else {
                intArrayOf(Color.parseColor("#8795E2"), Color.parseColor("#A594D4"))
            }
        ).apply {
            cornerRadius = dp(context, radiusDp).toFloat()
            setStroke(dp(context, 1), Color.argb(150, 255, 255, 255))
        }
    }

    fun legacyPillColor(hex: String): Int = when (hex.uppercase()) {
        "#FEECE8", "#402331" -> errorSoft
        "#EBF6F1", "#E0F2F1", "#15392F" -> successSoft
        "#EEF2FF", "#EDF4FE", "#17364A" -> primarySoft
        "#F0F2F5", "#202D4A" -> surfaceSoft
        else -> Color.parseColor(hex)
    }

    fun legacyTextColor(hex: String): Int = when (hex.uppercase()) {
        "#E05244", "#D93026" -> error
        "#009688", "#2BA471", "#43A047" -> success
        "#4F46E5", "#2E7BE6" -> primary
        "#94A3B8" -> textMuted
        else -> textSub
    }

    fun addPressFeedback(view: View) {
        var pressed = false
        fun release() {
            if (!pressed) return
            pressed = false
            view.animate().cancel()
            if (ValueAnimator.areAnimatorsEnabled()) {
                view.animate()
                    .scaleX(1f)
                    .scaleY(1f)
                    .translationY(0f)
                    .setDuration(240L)
                    .setInterpolator(OvershootInterpolator(1.35f))
                    .start()
            } else {
                view.scaleX = 1f
                view.scaleY = 1f
                view.translationY = 0f
            }
        }

        view.setOnTouchListener { target, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> if (target.isEnabled && ValueAnimator.areAnimatorsEnabled()) {
                    pressed = true
                    target.animate().cancel()
                    target.animate()
                        .scaleX(0.975f)
                        .scaleY(0.975f)
                        .translationY(-dp(target.context, 2).toFloat())
                        .setDuration(100L)
                        .setInterpolator(DecelerateInterpolator())
                        .start()
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> release()
                MotionEvent.ACTION_MOVE -> if (
                    event.x < 0 || event.y < 0 || event.x > target.width || event.y > target.height
                ) release()
            }
            false
        }
    }

    fun withAlpha(color: Int, alpha: Int): Int = Color.argb(
        alpha,
        Color.red(color),
        Color.green(color),
        Color.blue(color)
    )

    private fun dp(context: Context, value: Int): Int =
        (value * context.resources.displayMetrics.density + 0.5f).toInt().coerceAtLeast(1)

    private fun color(light: String, dark: String): Int =
        Color.parseColor(if (isDarkMode) dark else light)

    private fun applyNightMode() {
        AppCompatDelegate.setDefaultNightMode(
            if (isDarkMode) AppCompatDelegate.MODE_NIGHT_YES else AppCompatDelegate.MODE_NIGHT_NO
        )
    }
}

private class CyberBackdropDrawable(private val darkMode: Boolean) : Drawable() {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private var drawableAlpha = 255

    override fun draw(canvas: Canvas) {
        val area = bounds
        if (area.isEmpty) return
        val saveCount = canvas.save()
        canvas.clipRect(area)

        paint.alpha = drawableAlpha
        paint.shader = LinearGradient(
            area.left.toFloat(),
            area.top.toFloat(),
            area.right.toFloat(),
            area.bottom.toFloat(),
            if (darkMode) {
                intArrayOf(Color.parseColor("#1B2433"), Color.parseColor("#141A27"), Color.parseColor("#171E2C"))
            } else {
                intArrayOf(Color.parseColor("#F9FAFD"), Color.parseColor("#F1F4FA"), Color.parseColor("#F7F8FC"))
            },
            null,
            Shader.TileMode.CLAMP
        )
        canvas.drawRect(area, paint)

        paint.shader = RadialGradient(
            area.right * 0.86f,
            area.top + area.height() * 0.18f,
            area.width() * 0.74f,
            intArrayOf(if (darkMode) Color.argb(28, 123, 148, 223) else Color.argb(24, 126, 143, 213), Color.TRANSPARENT),
            null,
            Shader.TileMode.CLAMP
        )
        paint.alpha = drawableAlpha
        canvas.drawRect(area, paint)

        paint.shader = RadialGradient(
            area.left + area.width() * 0.12f,
            area.top + area.height() * 0.76f,
            area.width() * 0.8f,
            intArrayOf(if (darkMode) Color.argb(24, 165, 125, 210) else Color.argb(18, 181, 149, 213), Color.TRANSPARENT),
            null,
            Shader.TileMode.CLAMP
        )
        paint.alpha = drawableAlpha
        canvas.drawRect(area, paint)

        paint.style = Paint.Style.FILL
        canvas.restoreToCount(saveCount)
    }

    override fun setAlpha(alpha: Int) {
        drawableAlpha = alpha.coerceIn(0, 255)
        invalidateSelf()
    }

    override fun setColorFilter(colorFilter: ColorFilter?) {
        paint.colorFilter = colorFilter
        invalidateSelf()
    }

    @Deprecated("Deprecated in Java")
    override fun getOpacity(): Int = PixelFormat.TRANSLUCENT
}
