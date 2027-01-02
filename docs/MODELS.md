# AI models

An AI model is optional: every page works without one. With one, you can ask in plain language.

Open **Models**, then **Add model**. You can add several and switch between them in any conversation.

| What you have | Choose | What to do |
| --- | --- | --- |
| OpenAI API key | OpenAI | Paste the key, then press Find models. |
| ChatGPT plan, personal edition only | ChatGPT plan | Sign in on OpenAI's page and allow AstraForge to use your plan. No API key is needed. Your plan's limits apply. |
| Claude API key | Claude (Anthropic) | Paste a key from the Claude Console. |
| Gemini, Mistral, DeepSeek or OpenRouter key | The matching name | Paste the key, then press Find models. |
| Azure OpenAI | Azure OpenAI | Enter your resource address, key and deployment name. |
| No account, free on this PC | Ollama or LM Studio | Start the program, download a model in it, then press Find models. |
| Anything else that is OpenAI-compatible | Other compatible service | Enter the address ending in `/v1`, and a key if it needs one. |

Press **Test model** afterwards. It sends one short message, which online providers may charge for.

**Can I use my Claude Pro or Max plan?** No. Anthropic does not allow other apps to use those sign-ins, so Claude needs an API key, which is billed separately.

**Which model works best?** The strongest one you can connect. It chooses the right step more often and asks less. In our own first use, OpenAI's GPT Sol understood far more than a small Qwen model on a PC. This was an impression, not a benchmark. Use a local model when your organization does not let its data leave.

**Which local model should I pick?** One that fits your graphics memory. Set **Limits** to a context size the model and your PC can handle. If answers are cut off, raise Longest answer.

**How well does my model work here?** `python tools/try_model.py` asks it 40 everyday requests on an empty copy with sample data, and shows which ones it understood. Your own data is not touched.
