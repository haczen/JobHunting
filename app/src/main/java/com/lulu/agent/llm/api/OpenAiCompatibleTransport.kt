package com.lulu.agent.llm.api

import com.google.gson.Gson
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import com.lulu.agent.llm.config.ApiProtocol
import com.lulu.agent.llm.config.LlmConfig
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.suspendCancellableCoroutine
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

data class LlmResult(val text: String, val inputTokens: Int, val outputTokens: Int, val totalTokens: Int)

/**
 * 无状态的多协议适配层。
 *
 * 支持：Chat Completions / Responses / Messages(Anthropic) / Gemini generateContent，
 * 并提供模型列表拉取。
 */
class OpenAiCompatibleTransport(client: OkHttpClient = OkHttpClient()) {
    private val client = client.newBuilder()
        .connectTimeout(60, TimeUnit.SECONDS)
        .readTimeout(180, TimeUnit.SECONDS)
        .writeTimeout(60, TimeUnit.SECONDS)
        .callTimeout(180, TimeUnit.SECONDS)
        .followRedirects(false)
        .followSslRedirects(false)
        .retryOnConnectionFailure(false)
        .build()
    private val gson = Gson()

    suspend fun generate(
        config: LlmConfig,
        system: String,
        user: String,
        temperature: Double? = null,
        jsonMode: Boolean = true,
        timeoutSeconds: Long = 180L
    ): LlmResult {
        val payload = buildPayload(config, system, user, temperature, jsonMode)
        val request = Request.Builder()
            .url(config.endpoint())
            .header("Authorization", "Bearer ${config.apiKey}")
            .post(gson.toJson(payload).toRequestBody("application/json; charset=utf-8".toMediaType()))
            .build()

        val callClient = if (timeoutSeconds == 180L) client else client.newBuilder()
            .readTimeout(timeoutSeconds, TimeUnit.SECONDS)
            .callTimeout(timeoutSeconds, TimeUnit.SECONDS)
            .build()

        repeat(3) { attempt ->
            try {
                return parse(execute(callClient, request), config.protocol)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (e: IOException) {
                if (attempt == 2) throw IOException("API 网络请求失败，请检查网络后再试")
            } catch (e: HttpFailure) {
                if (!e.retryable || attempt == 2) throw e
            }
            delay(1000L shl attempt)
        }
        error("API 请求失败")
    }

    /** 拉取可用模型列表（返回模型 ID） */
    suspend fun listModels(config: LlmConfig): List<String> {
        val request = Request.Builder()
            .url(config.modelsEndpoint())
            .header("Authorization", "Bearer ${config.apiKey}")
            .header("Accept", "application/json")
            .get()
            .build()
        val raw = execute(client, request)
        return parseModelIds(raw)
    }

    private fun buildPayload(
        config: LlmConfig,
        system: String,
        user: String,
        temperature: Double?,
        jsonMode: Boolean
    ): Map<String, Any> {
        val payload = linkedMapOf<String, Any>("model" to config.model, "stream" to false)
        when (config.protocol) {
            ApiProtocol.CHAT_COMPLETIONS -> {
                payload["messages"] = listOf(
                    mapOf("role" to "system", "content" to system),
                    mapOf("role" to "user", "content" to user)
                )
                if (jsonMode) payload["response_format"] = mapOf("type" to "json_object")
            }
            ApiProtocol.RESPONSES -> {
                payload["input"] = listOf(
                    mapOf("role" to "system", "content" to system),
                    mapOf("role" to "user", "content" to user)
                )
                payload["store"] = false
                if (jsonMode) payload["text"] = mapOf("format" to mapOf("type" to "json_object"))
            }
            ApiProtocol.MESSAGES -> {
                // Anthropic 无 json_object；靠提示词约束 JSON（约定与现有提示词一致）
                payload["max_tokens"] = 4096
                payload["system"] = system
                payload["messages"] = listOf(mapOf("role" to "user", "content" to user))
            }
            ApiProtocol.GEMINI -> {
                val generationConfig = linkedMapOf<String, Any>()
                if (jsonMode) generationConfig["responseMimeType"] = "application/json"
                if (temperature != null) generationConfig["temperature"] = temperature
                payload["contents"] = listOf(
                    mapOf("role" to "user", "parts" to listOf(mapOf("text" to user)))
                )
                payload["systemInstruction"] = mapOf("parts" to listOf(mapOf("text" to system)))
                if (generationConfig.isNotEmpty()) payload["generationConfig"] = generationConfig
            }
        }
        // 仅对默认 DeepSeek Chat Completions 追加 temperature（沿用原约束，兼容不接受该参数的第三方）
        if (temperature != null &&
            config.endpoint().host == "api.deepseek.com" &&
            config.model == "deepseek-chat" &&
            config.protocol == ApiProtocol.CHAT_COMPLETIONS
        ) {
            payload["temperature"] = temperature
        }
        return payload
    }

    private class HttpFailure(code: Int) : IllegalStateException("API 请求失败，HTTP $code") {
        val retryable = code == 429 || code in 500..599
    }

    private suspend fun execute(callClient: OkHttpClient, request: Request): String =
        suspendCancellableCoroutine { continuation ->
            val call = callClient.newCall(request)
            continuation.invokeOnCancellation { call.cancel() }
            call.enqueue(object : Callback {
                override fun onFailure(call: Call, e: IOException) {
                    if (continuation.isActive) continuation.resumeWithException(e)
                }

                override fun onResponse(call: Call, response: Response) {
                    val result = runCatching {
                        response.use {
                            if (!it.isSuccessful) throw HttpFailure(it.code)
                            it.body?.string() ?: throw IllegalStateException("API 返回空响应")
                        }
                    }
                    if (continuation.isActive) result.fold(continuation::resume, continuation::resumeWithException)
                }
            })
        }

    private fun parse(raw: String, protocol: ApiProtocol): LlmResult {
        try {
            val body = JsonParser.parseString(raw).asJsonObject
            check(body.get("error")?.isJsonNull != false) { "API 返回错误" }
            val text: String
            val input: Int
            val output: Int
            val total: Int
            when (protocol) {
                ApiProtocol.CHAT_COMPLETIONS -> {
                    val choice = body.getAsJsonArray("choices").first().asJsonObject
                    val finish = choice.string("finish_reason")
                    check(finish == null || finish == "stop") { "模型输出未正常结束" }
                    val message = choice.getAsJsonObject("message")
                    check(message.string("refusal").isNullOrBlank()) { "模型拒绝回答" }
                    text = message.string("content").orEmpty()
                    val usage = body.usage()
                    input = usage?.number("prompt_tokens") ?: 0
                    output = usage?.number("completion_tokens") ?: 0
                    total = usage?.number("total_tokens") ?: (input + output)
                }
                ApiProtocol.RESPONSES -> {
                    check(body.string("status") == "completed") { "模型响应未完成" }
                    text = buildString {
                        for (item in body.getAsJsonArray("output")) {
                            val message = item.asJsonObject
                            if (message.string("type") != "message" || message.string("role") != "assistant") continue
                            check(message.string("status").let { it == null || it == "completed" }) { "模型输出未正常结束" }
                            for (part in message.getAsJsonArray("content")) {
                                val content = part.asJsonObject
                                check(content.string("type") != "refusal") { "模型拒绝回答" }
                                if (content.string("type") == "output_text") append(content.string("text").orEmpty())
                            }
                        }
                    }
                    val usage = body.usage()
                    input = usage?.number("input_tokens") ?: 0
                    output = usage?.number("output_tokens") ?: 0
                    total = usage?.number("total_tokens") ?: (input + output)
                }
                ApiProtocol.MESSAGES -> {
                    val parts = body.getAsJsonArray("content")
                    text = buildString {
                        for (part in parts) {
                            val content = part.asJsonObject
                            if (content.string("type") == "text") append(content.string("text").orEmpty())
                        }
                    }
                    val usage = body.usage()
                    input = usage?.number("input_tokens") ?: 0
                    output = usage?.number("output_tokens") ?: 0
                    total = input + output
                }
                ApiProtocol.GEMINI -> {
                    checkNotNull(body.get("candidates")?.takeUnless { it.isJsonNull }) { "模型未返回候选结果" }
                    val candidate = body.getAsJsonArray("candidates").first().asJsonObject
                    val finish = candidate.string("finishReason")
                    check(finish == null || finish == "STOP") { "模型输出未正常结束" }
                    val partsArray = candidate.getAsJsonObject("content").getAsJsonArray("parts")
                    text = buildString {
                        for (part in partsArray) append(part.asJsonObject.string("text").orEmpty())
                    }
                    val usage = body.get("usageMetadata")?.takeUnless { it.isJsonNull }?.asJsonObject
                    input = usage?.number("promptTokenCount") ?: 0
                    output = usage?.number("candidatesTokenCount") ?: 0
                    total = usage?.number("totalTokenCount") ?: (input + output)
                }
            }
            check(text.isNotBlank()) { "API 未返回有效文本" }
            return LlmResult(text, input, output, total)
        } catch (e: Exception) {
            throw IllegalStateException("API 响应解析失败：${e.message ?: "未知错误"}")
        }
    }

    private fun parseModelIds(raw: String): List<String> {
        val body = JsonParser.parseString(raw).asJsonObject
        if (body.has("data")) {
            return body.getAsJsonArray("data").mapNotNull { it.asJsonObject.string("id") }
        }
        if (body.has("models")) {
            return body.getAsJsonArray("models").mapNotNull { entry ->
                val obj = entry.asJsonObject
                obj.string("id") ?: obj.string("name")
            }
        }
        throw IllegalStateException("未能解析模型列表（缺少 data / models 字段）")
    }

    private fun JsonObject.string(name: String): String? = get(name)?.takeUnless { it.isJsonNull }?.asString
    private fun JsonObject.number(name: String): Int? = get(name)?.takeUnless { it.isJsonNull }?.asInt?.coerceAtLeast(0)
    private fun JsonObject.usage(): JsonObject? = get("usage")?.takeUnless { it.isJsonNull }?.asJsonObject
}