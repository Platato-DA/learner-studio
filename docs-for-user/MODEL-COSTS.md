# Model setup and cost

[简体中文](#模型接入与费用) · [Quick start](QUICKSTART.md) · [Privacy](PRIVACY.md)

## Connect a model

1. Start on the canvas. When you try to send a question without a model, choose a provider on the connection card. To change it later, open **Settings → Models & services**.
2. Create an API key in the provider's console. Copy the exact model ID from the same provider. Choose a model with tool calling to use course sources in tutoring. A chat subscription may have separate billing from the provider's API.
3. Select **Test and connect** to send a short test message. The test can incur a small charge. Success saves the connection. Return to the draft and send your question separately. The first cited answer also depends on whether the model supports and correctly uses the course tools.

| Cloud preset | Provider reference |
| --- | --- |
| DeepSeek | [Get an API key](https://platform.deepseek.com/api_keys) · [Models and pricing](https://api-docs.deepseek.com/quick_start/pricing/) |
| Qwen / Alibaba Cloud Model Studio | [Get an API key](https://help.aliyun.com/zh/model-studio/get-api-key/) · [Models and pricing](https://help.aliyun.com/zh/model-studio/model-pricing) |
| Kimi | [Get an API key](https://platform.kimi.com/console/api-keys) · [Model prices](https://platform.kimi.com/docs/pricing/chat) |
| Zhipu / BigModel | [Get an API key](https://www.bigmodel.cn/usercenter/proj-mgmt/apikeys) · [Pricing](https://www.bigmodel.cn/pricing) |
| SiliconFlow | [Get an API key](https://docs.siliconflow.cn/docs/userguide/quickstart) · [Model catalog and pricing](https://cloud.siliconflow.cn/models) |

For a local model, start [Ollama](https://ollama.com/) or [LM Studio](https://lmstudio.ai/) and load a model. Choose **Local models → Detect installed models**. For source-grounded answers, your local server and model must support tool calling. Local support is experimental. A small quantized 4–8B model often needs about 8–16 GB of total memory. Memory needs and answer quality depend on the model, context and hardware.

## Estimate your bill

learner studio has no app usage fee. You pay your cloud provider directly. Local inference uses your hardware and electricity. Model generation, repeated attempts and provider tools can each affect the bill. The provider's console and invoice are authoritative.

Under **Settings → Usage statistics**, enter the input and output rates per million tokens and select their currency. The app uses one pair of rates across models. Some older totals have no input and output split. The estimate covers the recorded tokens with a split, and provider caching, tiered rates, retries, tool fees and taxes may change the bill.

```text
Estimate = (input tokens ÷ 1,000,000 × input rate)
         + (output tokens ÷ 1,000,000 × output rate)
```

For example, at illustrative rates of ¥2 input and ¥8 output per million tokens, 200,000 input tokens and 50,000 output tokens cost an estimated ¥0.80. Use the current price for the exact model and currency you select. Set spending controls in your provider's console where available.

---

## 模型接入与费用

1. 从画布开始。未连接模型时，尝试发送问题会打开连接卡，在卡片上选择供应商。之后可从「设置 → 模型与服务」更换。
2. 在供应商控制台创建 API 密钥，并从模型列表复制完整模型 ID。要用课内出处辅助讲解，请选支持工具调用的模型。网页端会员与 API 可能分别计费。
3. 点「测试并连接」会发送一条简短请求，供应商可能计费。测试成功后自动保存连接，回到草稿后由你确认发送问题。是否能得到带出处的回答，还取决于模型能否正确调用课内工具。

云端预设支持 [DeepSeek](https://api-docs.deepseek.com/quick_start/pricing/)、[通义千问](https://help.aliyun.com/zh/model-studio/model-pricing)、[Kimi](https://platform.kimi.com/docs/pricing/chat)、[智谱](https://www.bigmodel.cn/pricing)和[硅基流动](https://cloud.siliconflow.cn/models)预设。

使用本地模型时，先启动 [Ollama](https://ollama.com/) 或 [LM Studio](https://lmstudio.ai/) 并加载模型，再在「本地模型」选择「检测已安装模型」。要生成带出处的回答，本地服务和模型都需支持工具调用。本地功能属于实验性，小型 4–8B 量化模型一般需约 8–16 GB 总内存，具体取决于模型、上下文长度和硬件。

应用本身不收取使用费。云模型由你和供应商直接结算，本地模型消耗自己的硬件和电力。在「设置 → 用量统计」可按每百万 Token 的输入、输出单价估算本月费用。应用用一组费率估算有输入和输出明细的用量。缓存、分段计费、重试、工具费和税费等，以供应商账单为准。

例如，每百万输入 ¥2、输出 ¥8 时，20 万输入加 5 万输出约 ¥0.80。这是演示用单价。请以所选模型当前的官方定价为准，有支出上限的供应商可在控制台设置。
