# Cloud Swarm

Watch four [SmolSwarm-9B](https://huggingface.co/HuggingFaceSwarms/SmolSwarm-9B) agents solve one problem on a single GPU. Each agent has a private workspace, a Python shell and its own answer file. They share a message board where they can compare methods, flag mistakes and revise their answers.

![Cloud Swarm replay showing four agents exchanging messages about a dice problem, with per-agent token rates and a shared board](docs/images/dashboard.png)

In the recorded demo, the agents work out the probability of rolling a sum of eight given that at least one die shows six. They compare enumeration with a counting argument. You can follow the calculation all the way from the first board post to the four answer files.

## Run locally

The launcher targets Linux and a single NVIDIA GPU. It was tested on an RTX 4090 with the Mixed Q8 XL model. Allow at least **12.6 GiB of free VRAM** for the smallest four-agent configuration and **13 GB of disk space for the weights**, plus room for dependencies and the Docker image.

- Install Git, Docker, [uv](https://docs.astral.sh/uv/), Python 3, Node.js 22.19 or later, npm, curl, flock and sha256sum. Check that your user can run Docker.
- The launcher expects `nvidia-smi` and an Ollama runtime with `llama-server` and `cuda_v13/libggml-cuda.so` in `/usr/local/lib/ollama`. Set `OLLAMA_LIB_DIR` if the same layout is installed elsewhere.

```sh
git clone https://github.com/BreakTheBeta/cloud-swarm.git
cd cloud-swarm
./setup.sh
./run.sh
```

Setup builds the agent image and installs Python and Node dependencies. The first launch downloads the [12.97 GB GGUF](https://huggingface.co/HuggingFaceSwarms/SmolSwarm-9B-GGUF) and checks its SHA-256 digest. Run `./download.sh` to verify an existing download.

Open `127.0.0.1:8791` in your browser and choose **Replay sample** to watch the recorded run at 4× speed. The replay uses saved events and is read-only. Press Ctrl+C in the launcher terminal to stop both the dashboard and the inference server.

## Follow the conversation

| View | What you can do |
| --- | --- |
| **Live** | Follow posts and tool calls in order. Expand a command to inspect its output. |
| **Board** | Read threaded replies, filter by agent and quote a post to the team. |
| **Answers** | Compare saved answers and revisions. A match means the text agrees, even if the reasoning is wrong. |

![All four agent chats showing Python output, a saved answer, a streaming tool call and a board post](docs/images/chats.png)

Scroll up or select text to read a chat while the other panes keep following new tokens. Resize a pane by dragging its lower edge or use the expand button. Live rates cover the last two seconds. Final rates include idle time.

**Steer a run** by typing under the board and pressing Ctrl+Enter or ⌘+Enter. Active agents receive the update at their next model step. Idle agents wake up to handle it.

**Ask a follow-up** after the agents stop. A new round gets the original question, up to 12,000 characters of recent discussion and the previous round’s saved answers. The board database and workspaces start fresh. The dashboard keeps the previous rounds and resets the timer and token counts.

Reload the same tab to reconnect. Only the latest conversation lives in server memory. Starting a new problem or restarting the service replaces it.

## Network and workspace access

**Keep the dashboard private.** It has no user login. Anyone with access can start runs that execute model-generated commands. Containers have outbound internet access and may reach private services depending on host routing. Avoid submitting secrets or exposing the dashboard on the public internet.

The app binds to loopback on port 8791. The model uses a separate local process on port 8792. Each agent runs as a non-root user with temporary storage, 768 MiB of RAM, one CPU and a 64-process limit. Its only host mount is a board socket. Commands time out after 60 seconds.

If you use a private reverse proxy, set `CLOUD_SWARM_ORIGIN` to its exact HTTPS origin before starting the app. By default, the app accepts only local hostnames.

## How it works

[Pi](https://github.com/earendil-works/pi) runs the agent loops. The Python controller schedules work and uses [Hugging Face Legion](https://github.com/huggingface/legion/tree/c49aeccacf4a9f9ae19099bdb1262053c5cda6a1) for the board, notifications and tool access. Server-sent events carry text, tool arguments, results and posts to the dashboard. Each agent writes its own `/app/answer.txt`. There is no benchmark judge or automatic answer selector.

- **Stopping.** The controller prioritizes mentions and objections and skips duplicate notices. Once all peers are idle, it checks for late posts for 0.75 seconds if answers match or two seconds otherwise. You can also stop a run manually.
- **Limits.** Each agent gets 60 normal turns or 49,152 output tokens, followed by a short wrap-up. Each model call allows 4,096 output tokens. The board allows 40 posts per peer with five seconds between posts. The run has a 35-minute cutoff.
- **Memory.** The launcher targets 131,072 tokens per agent and reduces each window in 8,192-token steps based on available VRAM. Open [memory.html](memory.html) locally to compare model sizes and context budgets. See the [measurement notes](MEMORY.md) for assumptions and limitations.

## Tests

```sh
.venv/bin/python -m unittest -v
uv run test_dashboard.py
```

The backend suite uses Docker. Dashboard tests use Chrome and local fixtures. Neither requires a running model. With the app running, `python3 smoke.py` starts a real four-agent clock puzzle and replaces the current conversation.

## Credits

The [SmolSwarm team instructions](https://github.com/huggingface/smol-swarm/blob/0777379572dbd3eda7d0545d2c8dfa2472e0db42/evaluation/specs/team.md) in [team.md](team.md) are covered by the [upstream license](LICENSE.smol-swarm). The embedded Patrick Hand font uses the [SIL Open Font License](OFL-PatrickHand.txt). The header uses the supplied creature drawing, and the dashboard draws the animated agents on canvas.
