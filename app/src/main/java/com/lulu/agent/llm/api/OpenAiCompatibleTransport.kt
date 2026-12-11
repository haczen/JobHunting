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
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.io.StringReader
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
        val candidates = modelEndpointCandidates(config)
        var lastError: Exception? = null
        var lastNote = ""
        for (url in candidates) {
            val request = Request.Builder()
                .url(url)
                .header("Authorization", "Bearer ${config.apiKey}")
                .header("Accept", "application/json")
                .get()
                .build()
            val raw = try {
                execute(client, request)
            } catch (e: HttpFailure) {
                lastError = e
                lastNote = "HTTP ${e.message?.substringAfterLast(' ')}"
                continue
            } catch (e: IOException) {
                lastError = e
                lastNote = "网络异常"
                continue
            }
            val ids = parseModelIds(raw)
            if (ids.isNotEmpty()) return ids
            lastNote = "返回内容不含模型列表"
        }
        throw IllegalStateException(
            "拉取模型失败：$lastNote。请确认 Base URL 填的是 API 根地址（如 https://windhub.cc 或 https://xxx/v1），" +
                "不要填站点页面地址；也可手动填写模型名。" 
                + (lastError?.message?.let { "（$it）" } ?: "")
        )
    }

    /** 依次尝试的候选模型地址，兼容 baseUrl 是否已包含 /v1 */
    private fun modelEndpointCandidates(config: LlmConfig): List<HttpUrl> {
        val base = config.baseUrl.trim().trimEnd('/')
        val paths = if (base.endsWith("/v1")) {
            listOf("$base/models")
        } else {
            listOf("$base/v1/models", "$base/models")
        }
        return paths.mapNotNull { it.toHttpUrlOrNull() }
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
            val reader = com.google.gson.stream.JsonReader(StringReader(raw))
            reader.isLenient = true
            val body = JsonParser.parseReader(reader).asJsonObject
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

    /**
     * 解析模型列表。网关返回的 JSON 未必完全规范（尾逗号、注释、BOM 等），
     * 因此先用宽松模式解析，失败再从原文里兜底提取 id。
     */
    private fun parseModelIds(raw: String): List<String> {
        val trimmed = raw.trim().removePrefix("\uFEFF")
        if (trimmed.startsWith("<")) {
            // 返回的是网页（多为 Base URL 指向了站点首页或路径拼错）
            return emptyList()
        }
        val body = runCatching {
            val reader = com.google.gson.stream.JsonReader(StringReader(trimmed))
            reader.isLenient = true
            JsonParser.parseReader(reader).asJsonObject
        }.getOrNull()

        if (body != null) {
            if (body.has("data")) {
                val ids = body.getAsJsonArray("data").mapNotNull { element ->
                    runCatching { element.asJsonObject.string("id") }.getOrNull()
                }
                if (ids.isNotEmpty()) return ids
            }
            if (body.has("models")) {
                val ids = body.getAsJsonArray("models").mapNotNull { entry ->
                    runCatching {
                        val obj = entry.asJsonObject
                        obj.string("id") ?: obj.string("name")
                    }.getOrNull()
                }
                if (ids.isNotEmpty()) return ids
            }
        }

        // 兜底：从任意文本中抓 "id":"xxx" / "name":"models/xxx"
        val found = Regex("\"(?:id|name)\"\\s*:\\s*\"([^\"]{1,120})\"")
            .findAll(trimmed)
            .map { it.groupValues[1] }
            .filter { it.isNotBlank() && !it.contains(" ") }
            .distinct()
            .toList()
        return found
    }

    private fun JsonObject.string(name: String): String? = get(name)?.takeUnless { it.isJsonNull }?.asString
    private fun JsonObject.number(name: String): Int? = get(name)?.takeUnless { it.isJsonNull }?.asInt?.coerceAtLeast(0)
    private fun JsonObject.usage(): JsonObject? = get("usage")?.takeUnless { it.isJsonNull }?.asJsonObject
}