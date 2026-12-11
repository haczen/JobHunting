package com.lulu.agent.data.pref

/**
 * 当前自动化求职的目标岗位类型。
 *
 * 该选择会同时影响岗位评估、首次破冰和后续多轮沟通的表达重点。
 */
enum class JobType(
    val storageValue: String,
    val displayName: String,
    val subtitle: String,
    val promptGuidance: String
) {
    FULL_TIME(
        storageValue = "FULL_TIME",
        displayName = "全职",
        subtitle = "长期发展 · 稳定合作",
        promptGuidance = "当前求职模式是【全职】。优先围绕长期稳定任职、职业发展、正式雇佣关系、团队协作、薪资福利与到岗安排沟通。若岗位明确只提供兼职、小时工或短期项目合作，应判为不匹配；不要把求职者表达成只接受短期任务。"
    ),
    PART_TIME(
        storageValue = "PART_TIME",
        displayName = "兼职",
        subtitle = "灵活合作 · 项目优先",
        promptGuidance = "当前求职模式是【兼职】。优先确认合作周期、每周可投入时间、远程或到岗方式、工作边界、交付节点、结算方式与时薪/项目报酬。若岗位明确要求全职到岗或只接受全职雇佣，应判为不匹配；要求不明确时不要擅自假设支持兼职。表达灵活但要专业，避免承诺全职到岗或虚构可投入时间。"
    );

    companion object {
        fun fromStorage(value: String?): JobType {
            return entries.firstOrNull { it.storageValue == value } ?: FULL_TIME
        }
    }
}
