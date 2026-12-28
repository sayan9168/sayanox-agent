"""Gradio web UI for Sayanox Agent (Chat, Team, Memory, Tools/MCP, Voice)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gradio as gr
from src.agent import SayanoxAgent

agent = SayanoxAgent(config_path="config.yaml")


async def respond(message: str, history: list):
    if not message.strip():
        return history
    reply = await agent.chat(message)
    return history + [(message, reply)]


async def run_team_task(task: str, mode: str):
    if not task.strip():
        return "Enter a task first.", ""
    res = await agent.run_team(task, mode=mode)
    trace = "\n\n".join(
        f"**{s.agent.title()}** — _{s.subtask}_\n{s.output}" for s in res.steps
    )
    return res.final_answer, trace


def add_memory_fact(fact: str, category: str):
    if not fact.strip():
        return list_facts_md()
    agent.memory.add_fact(fact, source="ui", category=category)
    return list_facts_md()


def list_facts_md():
    facts = agent.memory.list_facts(limit=50)
    if not facts:
        return "_No long-term facts stored yet._"
    return "\n".join(f"- `#{f['id']}` **[{f['category']}]** {f['fact']}" for f in facts)


async def summarize_now():
    return await agent.summarize_memory(prune=False)


def clear_memory():
    agent.memory.clear()
    return [], "_Memory cleared._"


def transcribe_voice(audio_path: str):
    if not audio_path:
        return ""
    try:
        return agent.voice.transcribe(audio_path)
    except Exception as e:
        return f"Voice error: {e}"


def tools_and_mcp_md():
    tool_lines = [f"- **{t['name']}**: {t['description']}" for t in agent.tools.list_info()]
    mcp_servers = agent.mcp.list_configured_servers()
    mcp_lines = [
        f"- **{s['name']}** ({s['transport']}) — {'connected' if s['connected'] else 'disconnected'}"
        for s in mcp_servers
    ] or ["_No MCP servers configured yet._"]
    return (
        "### Built-in & MCP Tools\n"
        + "\n".join(tool_lines)
        + f"\n\n### MCP Servers (SDK available: `{agent.mcp.available}`)\n"
        + "\n".join(mcp_lines)
    )


with gr.Blocks(title="Sayanox Agent", theme=gr.themes.Soft()) as demo:
    gr.Markdown(
        f"""
        # 🧠 {agent.name}
        Local-first personal AI agent · Model: `{agent.llm.model}` · Voice: `STT={agent.voice.detect_stt() or 'off'}` / `TTS={agent.voice.detect_tts() or 'off'}`
        """
    )

    with gr.Tab("💬 Chat"):
        chatbot = gr.Chatbot(height=460, label="Conversation")
        msg = gr.Textbox(placeholder="Type your message… (Bengali or English)", label="Message", lines=2)
        with gr.Row():
            send = gr.Button("Send", variant="primary")
            clear = gr.Button("Clear chat + memory")
        send.click(respond, inputs=[msg, chatbot], outputs=chatbot).then(lambda: "", None, msg)
        msg.submit(respond, inputs=[msg, chatbot], outputs=chatbot).then(lambda: "", None, msg)

    with gr.Tab("🤝 Multi-Agent Team"):
        team_task = gr.Textbox(placeholder="Describe a complex task for Planner, Researcher, Coder & Reviewer…", label="Task", lines=3)
        team_mode = gr.Radio(["sequential", "parallel"], value="sequential", label="Execution Mode")
        team_btn = gr.Button("Run Team", variant="primary")
        team_final = gr.Markdown(label="Final Synthesis")
        team_trace = gr.Markdown(label="Specialist Steps")
        team_btn.click(run_team_task, inputs=[team_task, team_mode], outputs=[team_final, team_trace])

    with gr.Tab("🧠 Memory"):
        with gr.Row():
            fact_input = gr.Textbox(placeholder="Add a durable fact (e.g. I live in Kolkata)", label="New Fact")
            fact_cat = gr.Dropdown(["general", "identity", "location", "preference", "work", "goal", "reminder"], value="general", label="Category")
            add_fact_btn = gr.Button("Save Fact", variant="primary")
        facts_view = gr.Markdown(value=list_facts_md())
        with gr.Row():
            refresh_facts = gr.Button("Refresh Facts")
            summarize_btn = gr.Button("Summarize Conversation")
        summary_view = gr.Markdown(label="Latest Summary")
        add_fact_btn.click(add_memory_fact, inputs=[fact_input, fact_cat], outputs=facts_view).then(lambda: "", None, fact_input)
        refresh_facts.click(list_facts_md, outputs=facts_view)
        summarize_btn.click(summarize_now, outputs=summary_view)
        clear.click(clear_memory, outputs=[chatbot, facts_view])

    with gr.Tab("🎙️ Voice"):
        gr.Markdown(f"Detected backends: `{agent.voice.status()}`")
        audio_in = gr.Audio(sources=["microphone", "upload"], type="filepath", label="Speak or Upload Audio")
        transcribe_btn = gr.Button("Transcribe with Local Whisper", variant="primary")
        transcript_out = gr.Textbox(label="Transcript", lines=3)
        transcribe_btn.click(transcribe_voice, inputs=audio_in, outputs=transcript_out)

    with gr.Tab("🛠️ Tools & MCP"):
        tools_view = gr.Markdown(value=tools_and_mcp_md())
        refresh_tools = gr.Button("Refresh")
        refresh_tools.click(tools_and_mcp_md, outputs=tools_view)

    with gr.Tab("🔌 Connectors (40)"):
        def connectors_md():
            rows = [
                f"- {c['icon']} **{c['name']}** (`{c['slug']}`) · _{c['category']}_ · "
                f"{'🟢 active' if (c['enabled'] and c['configured']) else ('🟡 needs config' if c['enabled'] else '⚪ off')}"
                for c in agent.connectors.list_status()
            ]
            return "### Built-in Connectors\n" + "\n".join(rows)

        conn_view = gr.Markdown(value=connectors_md())
        conn_refresh = gr.Button("Refresh Connectors")
        conn_refresh.click(connectors_md, outputs=conn_view)

    with gr.Tab("✨ Workflows & Notes"):
        wf_choices = [w["id"] for w in agent.workflows.list_workflows()]
        wf_select = gr.Dropdown(wf_choices, value=wf_choices[0] if wf_choices else None, label="Workflow Template")
        wf_input = gr.Textbox(placeholder="Enter topic, code, or notes…", label="Input", lines=3)
        wf_btn = gr.Button("Run Workflow", variant="primary")
        wf_out = gr.Markdown(label="Result")

        async def run_wf(wf_id: str, text: str):
            res = await agent.run_workflow(wf_id, text)
            return res["output"]

        wf_btn.click(run_wf, inputs=[wf_select, wf_input], outputs=wf_out)

    with gr.Tab("📚 Knowledge Base & Safety"):
        kb_title = gr.Textbox(label="Document Title", placeholder="Project Handbook")
        kb_body = gr.Textbox(label="Document Content", lines=4, placeholder="Paste text to index into local RAG…")
        kb_save = gr.Button("Index Document", variant="primary")
        kb_status = gr.Markdown()

        def save_kb(t: str, c: str):
            if not c.strip():
                return "_Enter content first._"
            res = agent.kb.add_document(t or "Untitled", c, source="gradio")
            return f"Indexed **#{res['id']} {res['title']}** ({res['chunks']} chunks)."

        kb_save.click(save_kb, inputs=[kb_title, kb_body], outputs=kb_status)

        audit_btn = gr.Button("View Recent Audit Log")
        audit_out = gr.Markdown()

        def load_audit():
            events = agent.safety.list_audit(limit=20)
            if not events:
                return "_No audit events yet._"
            return "\n".join(f"- `#{e['id']}` **{e['tool_name']}** [{e['status']}] ({e['duration_ms']}ms)" for e in events)

        audit_btn.click(load_audit, outputs=audit_out)

    with gr.Tab("🎭 Personas"):
        from src.personas import list_personas

        persona_choices = [p["id"] for p in list_personas()]
        persona_dd = gr.Dropdown(persona_choices, value=agent.active_persona, label="Select Agent Persona")
        persona_btn = gr.Button("Apply Persona", variant="primary")
        persona_status = gr.Markdown()

        def apply_p(pid: str):
            p = agent.set_persona(pid)
            return f"Active persona: {p['icon']} **{p['name']}** — {p['description']}"

        persona_btn.click(apply_p, inputs=persona_dd, outputs=persona_status)


if __name__ == "__main__":
    ui_cfg = agent.config.get("ui", {})
    demo.queue().launch(
        server_name=ui_cfg.get("host", "0.0.0.0"),
        server_port=int(ui_cfg.get("port", 7860)),
        share=bool(ui_cfg.get("share", False)),
    )
