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

object CyberGlassTheme {
    val background = Color.parseColor("#070B16")
    val surface = Color.parseColor("#121C31")
    val surfaceSoft = Color.parseColor("#17243A")
    val insetSurface = Color.parseColor("#101A2D")
    val border = Color.parseColor("#35506D")
    val primary = Color.parseColor("#62E7FF")
    val primaryStrong = Color.parseColor("#49D7FF")
    val primarySoft = Color.parseColor("#17364A")
    val secondary = Color.parseColor("#B794FF")
    val secondarySoft = Color.parseColor("#2A2346")
    val textMain = Color.parseColor("#F2F7FF")
    val textSub = Color.parseColor("#C0CDE2")
    val textMuted = Color.parseColor("#91A4C2")
    val success = Color.parseColor("#70F0C2")
    val successSoft = Color.parseColor("#15392F")
    val warning = Color.parseColor("#FFD17E")
    val warningSoft = Color.parseColor("#3B301D")
    val error = Color.parseColor("#FF91A5")
    val errorSoft = Color.parseColor("#402331")
    val info = Color.parseColor("#9ABEFF")
    val infoSoft = Color.parseColor("#202D4A")

    fun applySystemBars(activity: Activity) {
        activity.window.statusBarColor = background
        activity.window.navigationBarColor = background
        activity.window.decorView.systemUiVisibility = 0
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            activity.window.isStatusBarContrastEnforced = false
            activity.window.isNavigationBarContrastEnforced = false
        }
    }

    fun screenBackground(context: Context): Drawable = CyberBackdropDrawable(
        context.resources.displayMetrics.density
    )

    fun glassPanel(context: Context, radiusDp: Int, accent: Int = primary): GradientDrawable {
        return GradientDrawable(
            GradientDrawable.Orientation.TL_BR,
            intArrayOf(Color.argb(232, 27, 47, 76), Color.argb(220, 12, 21, 40))
        ).apply {
            cornerRadius = dp(context, radiusDp).toFloat()
            setStroke(dp(context, 1), withAlpha(accent, 116))
        }
    }

    fun inputSurface(context: Context, radiusDp: Int): GradientDrawable {
        return GradientDrawable(
            GradientDrawable.Orientation.TL_BR,
            intArrayOf(Color.parseColor("#17243A"), Color.parseColor("#10192B"))
        ).apply {
            cornerRadius = dp(context, radiusDp).toFloat()
            setStroke(dp(context, 1), Color.parseColor("#435B78"))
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
            intArrayOf(Color.parseColor("#44DCF7"), Color.parseColor("#6179FF"), Color.parseColor("#A970F4"))
        ).apply {
            cornerRadius = dp(context, radiusDp).toFloat()
            setStroke(dp(context, 1), Color.argb(150, 214, 249, 255))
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

    private fun withAlpha(color: Int, alpha: Int): Int = Color.argb(
        alpha,
        Color.red(color),
        Color.green(color),
        Color.blue(color)
    )

    private fun dp(context: Context, value: Int): Int =
        (value * context.resources.displayMetrics.density + 0.5f).toInt().coerceAtLeast(1)
}

private class CyberBackdropDrawable(private val density: Float) : Drawable() {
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
            intArrayOf(Color.parseColor("#101A32"), Color.parseColor("#070B16"), Color.parseColor("#080D1C")),
            null,
            Shader.TileMode.CLAMP
        )
        canvas.drawRect(area, paint)

        paint.shader = RadialGradient(
            area.right * 0.86f,
            area.top + area.height() * 0.18f,
            area.width() * 0.74f,
            intArrayOf(Color.argb(42, 29, 185, 224), Color.TRANSPARENT),
            null,
            Shader.TileMode.CLAMP
        )
        paint.alpha = drawableAlpha
        canvas.drawRect(area, paint)

        paint.shader = RadialGradient(
            area.left + area.width() * 0.12f,
            area.top + area.height() * 0.76f,
            area.width() * 0.8f,
            intArrayOf(Color.argb(36, 128, 83, 220), Color.TRANSPARENT),
            null,
            Shader.TileMode.CLAMP
        )
        paint.alpha = drawableAlpha
        canvas.drawRect(area, paint)

        paint.shader = null
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = density.coerceAtLeast(1f)
        paint.color = Color.argb(13, 99, 204, 255)
        paint.alpha = (13 * drawableAlpha / 255).coerceAtLeast(1)
        val spacing = 64f * density
        var x = area.left.toFloat()
        while (x <= area.right) {
            canvas.drawLine(x, area.top.toFloat(), x, area.bottom.toFloat(), paint)
            x += spacing
        }
        var y = area.top.toFloat()
        while (y <= area.bottom) {
            canvas.drawLine(area.left.toFloat(), y, area.right.toFloat(), y, paint)
            y += spacing
        }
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
