package com.lulu.agent.agent.supervisor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertNotNull
import org.junit.Test

class RiskDetectorTextTest {

    @Test
    fun ordinaryPageAndRetryCopyAreNotRiskSignals() {
        assertNull(RiskDetector.detectFromText("请稍后再试，系统繁忙"))
        assertNull(RiskDetector.detectFromText("工作流程中提到操作过于频繁时，请稍后重试"))
        assertNull(RiskDetector.detectFromText("人脸识别登录入口"))
    }

    @Test
    fun explicitVerificationAndAccountBlocksAreDetected() {
        assertEquals(
            RiskDetector.RiskType.CAPTCHA_SLIDER,
            RiskDetector.detectFromText("请拖动滑块完成拼图")?.type
        )
        assertEquals(
            RiskDetector.RiskType.FACE_RECOGNITION,
            RiskDetector.detectFromText("请进行人脸验证")?.type
        )
        assertNull(RiskDetector.detectFromText("人脸识别登录入口"))
        assertEquals(
            RiskDetector.RiskType.ACCOUNT_RESTRICTED,
            RiskDetector.detectFromText("账号已被限制，暂停打招呼功能")?.type
        )
    }

    @Test
    fun frequentOperationRequiresRestrictionContext() {
        assertNull(RiskDetector.detectFromText("操作过于频繁"))
        assertNotNull(RiskDetector.detectFromText("操作过于频繁，访问受限，请稍后再试"))
    }
}
