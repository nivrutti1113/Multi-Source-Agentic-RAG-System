"""Hugging Face Spaces (Free Gradio SDK) + FastAPI bridge entrypoint on port 7860."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("GRADIO_SSR_MODE", "false")

import uvicorn


def _configure_writable_runtime_dirs() -> None:
    """Use /tmp storage when running inside Hugging Face Spaces or when repo data/ is read-only."""
    project_root = Path(__file__).resolve().parent
    data_dir = project_root / "data"
    is_hf_space = bool(os.environ.get("SPACE_ID"))

    writable_local = False
    if not is_hf_space:
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            probe = data_dir / ".write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            writable_local = True
        except OSError:
            writable_local = False

    if is_hf_space or not writable_local:
        tmp_base = Path(os.environ.get("MULTIRAG_TMP_DIR", "/tmp/multirag_data"))
        for sub in ("chroma_db", "checkpoints", "tenants"):
            (tmp_base / sub).mkdir(parents=True, exist_ok=True)

        hf_cache = Path(os.environ.get("HF_HOME", "/tmp/huggingface"))
        hf_cache.mkdir(parents=True, exist_ok=True)

        os.environ.setdefault("HF_HOME", str(hf_cache))
        os.environ.setdefault("SENTENCE_TRANSFORMERS_HOME", str(hf_cache))
        os.environ.setdefault("CHROMA_PERSIST_DIR", str(tmp_base / "chroma_db"))
        os.environ.setdefault("TENANTS_DIR", str(tmp_base / "tenants"))
        os.environ.setdefault("SQLITE_DB_PATH", str(tmp_base / "checkpoints" / "conversations.db"))
        os.environ.setdefault("TELEMETRY_DB_PATH", str(tmp_base / "checkpoints" / "telemetry.db"))


_configure_writable_runtime_dirs()

from backend.main import app as fastapi_app  # noqa: E402

try:
    import gradio as gr

    def _compute_status_impl() -> str:
        from backend.main import get_agent
        from src.config import get_settings

        settings = get_settings()
        agent = get_agent()
        chunks = agent.retriever.collection_count()
        return (
            f"Status: OK | Model: {settings.groq_model} | "
            f"Retrieval: {settings.retrieval_mode} | Default Chunks: {chunks}"
        )

    try:
        import spaces

        @spaces.GPU(duration=10)
        def _inspect_compute_status() -> str:
            return _compute_status_impl()
    except ImportError:
        def _inspect_compute_status() -> str:
            return _compute_status_impl()

    with gr.Blocks() as _status_ui:
        gr.Markdown(
            """
            # Multi-Source Agentic RAG — FastAPI Backend
            Backend API is live on port **7860** for your Vercel Next.js frontend.

            - Health Check: [`/api/health`](/api/health)
            - Interactive Swagger Docs: [`/docs`](/docs)
            - Chat SSE Stream: `POST /api/chat/stream`
            """
        )
        _check_btn = gr.Button("Check Backend & Compute Status")
        _status_out = gr.Textbox(label="Backend Runtime Status")
        _check_btn.click(fn=_inspect_compute_status, outputs=_status_out)

    app = gr.mount_gradio_app(fastapi_app, _status_ui, path="/")
except ImportError:
    app = fastapi_app


if __name__ == "__main__":
    port_str = (
        os.environ.get("GRADIO_SERVER_PORT")
        or os.environ.get("SERVER_PORT")
        or os.environ.get("PORT")
        or "7860"
    )
    print(
        "hf_app_boot_env:",
        {
            "GRADIO_SERVER_PORT": os.environ.get("GRADIO_SERVER_PORT"),
            "SERVER_PORT": os.environ.get("SERVER_PORT"),
            "PORT": os.environ.get("PORT"),
            "chosen_port": port_str,
        },
        flush=True,
    )
    uvicorn.run(app, host="0.0.0.0", port=int(port_str))
