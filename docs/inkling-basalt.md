# Inkling 2 Mini Unbound v3 on an RTX 5070 Ti

This Windows machine serves a local model over an OpenAI-compatible API. OpenCode and Pi have both used it to read a file through a tool call. `codex-witness --model` passes a model ID to the Codex App Server. Using this deployment as a witness advisor still needs an end-to-end check through that server.

## Host and model

| Component | Deployed configuration |
| --- | --- |
| Host | Windows 11 Pro x64, build 26300. Intel Core Ultra 7 265K (20 cores), 48 GiB RAM. |
| GPU | NVIDIA GeForce RTX 5070 Ti, 16 GB VRAM, driver 621.01 |
| Engine | Basalt 0.5.7, native Windows x64. On this host, 0.6.0 loaded the weights but the first inference request failed in `experts_gate_up`. |
| Weights | `Inkling-2-Mini-Unbound-v3-NVFP4-q8.basalt` (19,734,300,585 bytes) |
| Verified SHA-256 | `63cfce164daa9c35dd111ed28275c6f0e2a7173eaed292c9ef1636a0360072e6` |
| Serving profile | 131,072 tokens shared by input and output, one request at a time, FP8 KV cache, dynamic vision |
| Memory placement | `expert-cache=1120`, `vram-reserve-mib=600`. Basalt reported 6.3 GiB of weights on the GPU and 10.8 GiB in system RAM. |
| Generation | DSpark `spec=8`, temperature 0.6, top_p 1.0, default reasoning effort `low` |

[Model download and card](https://huggingface.co/nokeepai/Inkling-2-Mini-Unbound-Basalt) · [Basalt 0.5.7 release](https://github.com/jesdga95/basalt/releases/tag/v0.5.7)

## Run and connect

On the model host, run `inkling start` in PowerShell or cmd, `inkling status` to check readiness and `inkling stop` to unload it. The launchers use `%LOCALAPPDATA%\UnboundBasalt\server.json`.

A client on the same LAN uses `http://<model-host>:8088/v1`, model ID `inkling-2-mini-unbound-v3`, and the host's bearer token. From a client with `BASALT_HOST` and `BASALT_API_KEY` set, check the model list in PowerShell:

```powershell
$headers = @{ Authorization = "Bearer $env:BASALT_API_KEY" }
(Invoke-RestMethod "http://${env:BASALT_HOST}:8088/v1/models" -Headers $headers).data.id
```

OpenCode CLI 2.4.2 on the host uses `basalt/inkling-2-mini-unbound-v3` by default. The OpenCode and Pi profiles allow up to 4,096 output tokens within the 131,072-token context.

## Measured performance

Measurements from 2026-11-29 used the streaming API on the Windows host. The short-prompt figures are medians of three requests, each capped at 256 output tokens. The near-limit result is a single uncached request.

| Context setting | Workload | Generation |
| --- | --- | ---: |
| 32,768 (previous profile) | Short prompts, 29–30 input tokens | 105.7 tok/s |
| 131,072 (current profile) | Same short prompts | 83.0 tok/s |
| 131,072 (current profile) | 130,329 input tokens, 181 output tokens | 79.6 tok/s |

On the near-limit request, Basalt read 3,181.8 input tokens/s. The first streamed fragment arrived at 41.13 s and the request finished at 43.29 s. The model returned all three reference codes placed near the beginning, middle and end of the input.
