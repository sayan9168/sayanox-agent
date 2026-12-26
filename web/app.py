"""Gradio web UI for Sayanox Agent."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys

# allow importing from parent
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gradio as gr
from src.agent import SayanoxAgent

agent = SayanoxAgent(config_path="config.yaml")


async def respond(message: str, history: list):
    if not message.strip():
        return history
    reply = await agent.chat(message)
    history = history + [(message, reply)]
    return history


def clear_memory():
    agent.memory.clear()
    return []


with gr.Blocks(title="Sayanox Agent", theme=gr.themes.Soft()) as demo:
    gr.Markdown(
        f"""
        # 🧠 {agent.name}
        Local-first personal AI agent (inspired by Meta Muse)  
        Model: `{agent.llm.model}` · Tools: {', '.join(agent.tools.names())}
        """
    )

    chatbot = gr.Chatbot(height=500, label="Conversation")
    msg = gr.Textbox(placeholder="Type your message… (Bengali or English)", label="Message", lines=2)
    with gr.Row():
        send = gr.Button("Send", variant="primary")
        clear = gr.Button("Clear chat + memory")

    send.click(respond, inputs=[msg, chatbot], outputs=chatbot).then(lambda: "", None, msg)
    msg.submit(respond, inputs=[msg, chatbot], outputs=chatbot).then(lambda: "", None, msg)
    clear.click(clear_memory, outputs=chatbot)

if __name__ == "__main__":
    demo.queue().launch(
        server_name=agent.config.get("ui", {}).get("host", "127.0.0.1"),
        server_port=agent.config.get("ui", {}).get("port", 7860),
        share=agent.config.get("ui", {}).get("share", False),
    )
