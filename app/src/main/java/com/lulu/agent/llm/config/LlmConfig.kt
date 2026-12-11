package com.lulu.agent.llm.config

import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

/**
 * 支持的模型接口协议。
 *
 * - [CHAT_COMPLETIONS]  OpenAI `/chat/completions`
 * - [RESPONSES]         OpenAI `/responses`
 * - [MESSAGES]          Anthropic `/v1/messages`（及各类兼容网关的 `/v1/messages`）
 * - [GEMINI]            Gemini `/v1beta/models/{model}:generateContent`
 */
enum class ApiProtocol(val path: String, val label: String) {
    CHAT_COMPLETIONS("chat/completions", "Chat Completions"),
    RESPONSES("responses", "Responses"),
    MESSAGES("v1/messages", "Messages (Anthropic)"),
    GEMINI("v1beta/models/{model}:generateContent", "Gemini generateContent")
}

data class LlmConfig(
    val baseUrl: String = "https://api.deepseek.com/",
    val apiKey: String = "",
    val model: String = "deepseek-chat",
    val protocol: ApiProtocol = ApiProtocol.CHAT_COMPLETIONS
) {
    fun validated(): LlmConfig {
        val url = baseUrl.trim().toHttpUrlOrNull()
        require(url != null && (url.scheme == "https" || url.scheme == "http")) { "Base URL 必须是有效的 HTTP(S) 地址" }
        require(url.username.isEmpty() && url.password.isEmpty() && url.query == null && url.fragment == null) {
            "Base URL 不能包含凭证、查询串或片段"
        }
        val path = url.encodedPath.trimEnd('/')
        require(
            !path.endsWith("/chat/completions") &&
                !path.endsWith("/responses") &&
                !path.endsWith("/v1/messages") &&
                !path.endsWith(":generateContent") &&
                !path.endsWith("/models")
        ) {
            "请填写 API 根地址，不要在末尾附加具体接口路径"
        }
        require(apiKey.isNotBlank() && apiKey.trim().all { it.code in 33..126 }) { "请填写有效的 API Key" }
        require(model.isNotBlank()) { "请填写模型名称" }
        return copy(baseUrl = url.toString().trimEnd('/') + "/", apiKey = apiKey.trim(), model = model.trim())
    }

    /** 生成接口地址；Gemini 协议需要把模型名拼进路径 */
    fun endpoint(): HttpUrl {
        val base = baseUrl.trim().trimEnd('/')
        val path = if (protocol == ApiProtocol.GEMINI) {
            "v1beta/models/" + model + ":generateContent"
        } else {
            protocol.path
        }
        return requireNotNull((base + "/" + path).toHttpUrlOrNull()) { "API 地址无效" }
    }

    /** 拉取模型列表的地址（优先 `/v1/models`） */
    fun modelsEndpoint(): HttpUrl {
        val base = baseUrl.trim().trimEnd('/')
        return requireNotNull((base + "/v1/models").toHttpUrlOrNull()) { "API 地址无效" }
    }

    // 绝不在诊断或数据类输出里泄露凭证
    override fun toString() = "LlmConfig(model=$model, protocol=$protocol, apiKey=<redacted>)"

    companion object {
        fun fromStored(key: String?, url: String?, model: String?, protocol: String?): LlmConfig = LlmConfig(
            apiKey = key.orEmpty().trim(),
            baseUrl = url ?: "https://api.deepseek.com/",
            model = model ?: "deepseek-chat",
            protocol = protocol?.let { value ->
                ApiProtocol.entries.firstOrNull { it.name == value }
                    ?: throw IllegalArgumentException("接口协议无效，请重新填写 API 配置")
            } ?: ApiProtocol.CHAT_COMPLETIONS
        )
    }
}
