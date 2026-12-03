# Local model candidates — 3 December 2026

No model was downloaded or benchmarked. These are registry candidates for an authorized isolated pilot, not a selected production model. The current 2 vCPU monitoring VM showed CPU and I/O pressure, and the development Mac had about 11 GiB free disk with an 8 GiB Docker memory limit at inspection. The candidate Ollama container is capped at 2 GiB, so even a model whose stored file is smaller than 2 GiB may fail once inference and context memory are included.

| Candidate | Published stored size and quantization | Why evaluate | Limit |
| --- | --- | --- | --- |
| [Qwen3 0.6B](https://ollama.com/library/qwen3) | 523 MB; verify exact tag digest and quantization before pull | Smallest registry tool-capable member for a resource baseline | Capability on Nawari questions and tool calls is unmeasured. |
| [Qwen3 1.7B](https://ollama.com/library/qwen3) | 1.4 GB; verify exact tag digest and quantization before pull | Next quality step if 0.6B fails | Runtime memory may exceed the 2 GiB candidate cap. |
| [Llama 3.2 1B](https://ollama.com/library/llama3.2%3A1b) | 1.3 GB, Q8_0 | Small registry tool-capable alternative for summarization and retrieval | Meta's community licence needs organizational review; runtime quality is unmeasured. |
| [Gemma 3 1B](https://ollama.com/library/gemma3%3A1b) | 806 MB, Q4_K_M | Small question-answering and summarization comparison | Official registry entry does not mark this tag as tool-capable; keep it outside tool-driven acceptance unless verified. Gemma terms need review. |
| [Granite 4 3B](https://ollama.com/library/granite4%3A3b) | 2.1 GB, Q4_K_M | Registry describes tool-calling and RAG support | Model file alone exceeds the current Ollama memory cap. |
| [Qwen3 4B](https://ollama.com/library/qwen3%3A4b) | 2.5 GB, Q4_K_M | Candidate for better tool selection if smaller models fail | Needs a separately measured memory and CPU budget. |
| [Mistral 7B v0.3](https://ollama.com/library/mistral%3A7b) | 4.4 GB, Q4_K_M | Registry documents function-calling support | Far beyond the current 2 GiB Ollama cap; compare only after smaller candidates fail and an isolated host is measured. |

The first isolated run should use one small pinned model, one concurrent request, the [ten-case acceptance set](evaluation.md), and a measured context limit. Record model manifest digest, exact Ollama version, quantization, first-token and total latency, peak RSS, CPU, swap, disk I/O, and monitoring impact. Reject a model for unauthorized tool calls, invented evidence, missing source/timestamp, or incorrect HA/incident interpretation even if its prose is fluent. Do not increase the candidate container limit or pull larger models on `mon-grafana01` without a new resource baseline and deployment review.
