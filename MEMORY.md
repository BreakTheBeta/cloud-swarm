# Cloud Swarm memory planner

Open memory.html locally. The initial scenario assumes an otherwise idle RTX 4090. All sizes in binary units. The CUDA backend reported 24,163 MiB usable. Reserve 1,536 MiB for driver, runtime and peaks by default. Increasing the reserve also models other GPU applications. With 3.5 GiB of other applications, use 5 GiB.

## Method

I used the bundled llama.cpp server (b42b7e6d3) and its CUDA 13 backend. The initial fit pass computed weight placement using the first 16 MB of each [official GGUF file](https://huggingface.co/HuggingFaceSwarms/SmolSwarm-9B-GGUF/tree/610fb7db8056e97f54ee9ade9e97d038504cda4b) expanded to file length with sparse zeroes. These files only represented tensor shapes and types. No inference was performed. GPU placement includes all 33 offloadable layers. Input embeddings stay mapped on the host. Host figures omit tokenizer, checkpoints, OS file cache and other process memory.

Settings were -fa on -b 512 -ub 256 --ctx-checkpoints 4 with equal-sized separate slots. Set -np to the agent count and -c to count times tokens per agent. Use the same cache type for -ctk and -ctv. Other builds and unified caches can change the numbers.

The embedded data contains the model, context, compute and host weight MiB from each 4 × 64K Q8 cache plan. The compute grid uses Q8_0 weights for all cache formats and slot counts. The planner interpolates between sampled context sizes and extends the final slope for oversized configurations. Values are rounded to MiB. The 8K step maxima are planning estimates. Validate with real prompts before relying on a boundary.

The [model configuration](https://huggingface.co/HuggingFaceSwarms/SmolSwarm-9B/blob/main/config.json) gives eight full attention layers × four KV heads × 256 dimensions × two for keys and values. Per token, 16,384 elements cost 32 KiB FP16, 17 KiB Q8_0 or 9 KiB Q4_0 including block scales. The other 24 layers use recurrent state, 50.25 MiB per slot in this build. The model limit is 262,144 tokens per slot. Context includes prompt, chat template, history, tool results and output.

## Allocation cross-check

Q8_0 placeholder, four slots, 262,144 total tokens, Q8_0 cache, --fit off -ngl 999 --no-warmup. Observed 14,120 MiB for the process in nvidia-smi after buffer allocation. CUDA weights 8,045 MiB, KV 4,352 MiB, state 201 MiB and compute 1,088 MiB sum to 13,686 MiB. The 434 MiB difference is one startup observation. Generation peaks, accuracy and throughput remain unmeasured.
