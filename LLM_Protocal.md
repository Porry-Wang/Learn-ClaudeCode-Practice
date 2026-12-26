# 两套协议的输入输出

## OpenAI Chat Completions

请求 `POST /v1/chat/completions`，鉴权 `Authorization: Bearer <key>`：

```json
{
  "model": "gpt-4o-mini",
  "max_tokens": 4096,
  "messages": [

    {
      "role": "system",
      "content": "你是编码助手"
    },

    {
      "role": "user",
      "content": "读 a.txt"
    },

    {
      "role": "assistant",
      "content": "",
      "tool_calls": [
        {
          "id": "call_1",
          "type": "function",
          "function": {
            "name": "read_file",
            "arguments": "{\"path\":\"a.txt\"}"
          }
        }
      ]
    },

    {
      "role": "tool",
      "tool_call_id": "call_1",
      "content": "文件内容"
    }
  ],
  "tools": [
    {
      "type": "function",
      "function": {
        "name": "read_file",
        "description": "读文件",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {"type": "string"}
          }
        }
      }
    }
  ]
}
```

响应：
> 有工具调用
```json
{
  "id": "chatcmpl-yyy",
  "choices": [
    {
      "index": 0,
      "message": {
        "role": "assistant",
        "content": null,
        "tool_calls": [
          {
            "id": "call_1",
            "type": "function",
            "function": {
              "name": "read_file",
              "arguments": "{\"path\":\"a.txt\"}"
            }
          }
        ]
      },
      "finish_reason": "tool_calls"
    }
  ],
  "usage": {
    "prompt_tokens": 118,
    "completion_tokens": 15,
    "total_tokens": 133
  }
}
```

> 无工具调用
```json
{
  "id": "chatcmpl-xxx",
  "choices": [
    {
      "index": 0,
      "message": {
        "role": "assistant",
        "content": "读完了",
        "tool_calls": []
      },
      "finish_reason": "stop"
    }
  ],
  "usage": {
    "prompt_tokens": 120,
    "completion_tokens": 8,
    "total_tokens": 128
  }
}
```

要点：
1. system 是 messages 里的一种 role；
2. 工具调用挂在 assistant 消息上，工具结果是独立的 `role:"tool"` 消息、靠 `tool_call_id` 配对；
3. `arguments` 是 JSON **字符串**；tools 外面包一层 `{"type":"function","function":{...}}`；
4. 响应有 `choices` 数组外壳；终止信号叫 `finish_reason`（stop / tool_calls / length）。

## Anthropic Messages

请求 `POST /v1/messages`，鉴权 `x-api-key: <key>` + `anthropic-version: 2023-06-01` 头：

```json
{
  "model": "claude-sonnet-4-5",
  "max_tokens": 4096,
  "system": "你是编码助手",
  "messages": [
    {
      "role": "user",
      "content": [
        {
          "type": "text",
          "text": "读 a.txt"
        }
      ]
    },
    {
      "role": "assistant",
      "content": [
        {
          "type": "text",
          "text": "我来读"
        },
        {
          "type": "tool_use",
          "id": "toolu_1",
          "name": "read_file",
          "input": {
            "path": "a.txt"
          }
        }
      ]
    },
    {
      "role": "user",
      "content": [
        {
          "type": "tool_result",
          "tool_use_id": "toolu_1",
          "content": "文件内容"
        }
      ]
    }
  ],
  "tools": [
    {
      "name": "read_file",
      "description": "读文件",
      "input_schema": {
        "type": "object",
        "properties": {
          "path": {
            "type": "string"
          }
        }
      }
    }
  ]
}
```

响应：

```json
{
  "id": "msg_xxx",
  "type": "message",
  "role": "assistant",
  "content": [
    {"type": "text", "text": "读完了"},
    {"type": "tool_use", "id": "toolu_2", "name": "...", "input": {}}
  ],
  "stop_reason": "end_turn",
  "usage": {"input_tokens": 120, "output_tokens": 8}
}
```

要点：
1. system 是**顶层参数**，messages 只有 user/assistant 两种 role；
2. content 是**块数组**（text / tool_use / tool_result / thinking / image），不是纯字符串；
3. 工具调用是 assistant content 里的块，工具结果塞进**下一条 user 消息**的块里（没有 tool role）；
4. `input` 是 JSON **对象**不是字符串；
5. `max_tokens` **必填**；tools 扁平（name/description/input_schema，无 function 外壳）；
6. 响应**没有 choices 外壳**，顶层就是 message；终止信号叫 `stop_reason`（end_turn / tool_use / max_tokens）。

## 对比速查

| 维度 | OpenAI | Anthropic |
|---|---|---|
| system 位置 | messages 里的 role | 顶层参数 |
| content 形态 | 字符串 | 块数组（text/tool_use/…） |
| 工具调用位置 | assistant.tool_calls | assistant content 的 tool_use 块 |
| 工具结果 | 独立 role:"tool" 消息 | user 消息里的 tool_result 块 |
| 配对键 | tool_call_id | tool_use_id |
| 工具入参 | arguments：JSON 字符串 | input：JSON 对象 |
| tools schema | function 外壳 + parameters | 扁平 + input_schema |
| max_tokens | 可选 | 必填 |
| 响应外壳 | choices[0].message | 顶层 message |
| 终止信号 | finish_reason | stop_reason |
| 用量字段 | prompt/completion_tokens | input/output_tokens |
| 鉴权 | Bearer 头 | x-api-key + version 头 |
| 流式 | 统一 delta chunk + [DONE] | 分事件类型（content_block_delta 等） |

## 落到本项目

这张表正好解释了 ADR 里「第二个非 OpenAI 原生协议出现再评估策略」的触发点长什么样：要接 Anthropic，不是换个 base_url，而是写一个新适配器做六处翻译——system 从历史头部抽到顶层、content 块数组与字符串互转、tool 结果消息转成 user 的 tool_result 块、input 对象与 arguments 字符串互转、stop_reason 映射回我们的终态、usage 字段改名。内部 `Message` 和主循环可以不动，这正是 Provider 缝留可逆性的价值。流式那列的差异（统一 delta vs 分事件）也是 #15 流式批次将来要按协议分别解析的原因。

需要的话我可以把任一侧的流式 chunk 形状也展开，或对照官方文档核一遍最新参数——上面是核心文本+工具子集，省略了 image、thinking、cache 等扩展块。