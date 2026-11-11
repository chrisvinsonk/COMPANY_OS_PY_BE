import asyncio
from typing import TypedDict, Any
from langgraph.graph import StateGraph, END
from langchain_openai import ChatOpenAI
from langchain_core.runnables import RunnableConfig
from ..config import get_settings
from .prompts import EXECUTIVES, BOARD_SYNTHESIS_PROMPT

class BoardState(TypedDict, total=False):
    title: str
    agenda: str
    founder_context: str
    assessments: dict[str, str]
    critiques: dict[str, str]
    recommendation: str
    rationale: str
    dissent: str
    provider_metadata: dict[str, dict[str, str]]

def llm_for(role: str):
    settings = get_settings()
    provider = settings.provider_for(role).lower()
    model = settings.model_for(role)
    if provider == "local":
        return ChatOpenAI(model=model, base_url=settings.local_base_url,
                          api_key=settings.local_api_key, temperature=0.2, max_retries=1), provider, model
    if provider == "cloud":
        if not settings.cloud_api_key:
            raise RuntimeError(f"{role} is routed to cloud but CLOUD_API_KEY is empty.")
        return ChatOpenAI(model=model, base_url=settings.cloud_base_url,
                          api_key=settings.cloud_api_key, temperature=0.2, max_retries=2), provider, model
    raise ValueError(f"Unsupported provider '{provider}' for {role}; use local or cloud.")

def content_text(response: Any) -> str:
    content = response.content
    return content.strip() if isinstance(content, str) else str(content).strip()

async def emit_progress(
    config: RunnableConfig,
    event_type: str,
    phase: str,
    message: str,
    role: str | None = None,
):
    callback = (config.get("configurable") or {}).get("progress_callback")
    if callback:
        await callback({
            "event_type": event_type,
            "phase": phase,
            "role": role,
            "message": message,
        })

async def call_role(role: str, system: str, user: str):
    llm, provider, model = llm_for(role)
    response = await llm.ainvoke([("system", system), ("human", user)])
    return content_text(response), provider, model

async def assess(state: BoardState, config: RunnableConfig):
    settings = get_settings()
    semaphore = asyncio.Semaphore(max(1, settings.agent_concurrency))
    phase = "assessment"
    await emit_progress(config, "phase_started", phase, "Independent assessment round started.")
    user = (
        f"BOARD MEETING: {state['title']}\nAGENDA: {state['agenda']}\n"
        f"FOUNDER CONTEXT: {state.get('founder_context', '')}\n\n"
        "Prepare your independent assessment. You have not seen other executives' views. "
        "Be explicit about assumptions and missing evidence."
    )
    async def run(role):
        async with semaphore:
            await emit_progress(
                config, "agent_started", phase, f"{role} started an independent assessment.", role
            )
            try:
                result, provider, model = await call_role(role, EXECUTIVES[role]["prompt"], user)
            except Exception as exc:
                await emit_progress(
                    config, "agent_failed", phase, f"{role} assessment failed: {exc}", role
                )
                raise
            await emit_progress(
                config, "agent_completed", phase, f"{role} completed its independent assessment.", role
            )
            return role, result, provider, model
    results = await asyncio.gather(*(run(role) for role in EXECUTIVES), return_exceptions=True)
    failures = [result for result in results if isinstance(result, BaseException)]
    if failures:
        raise failures[0]
    assessments, metadata = {}, {}
    for role, result, provider, model in results:
        assessments[role] = result
        metadata[role] = {"provider": provider, "model": model}
    await emit_progress(config, "phase_completed", phase, "Independent assessment round completed.")
    return {"assessments": assessments, "provider_metadata": metadata}

async def challenge(state: BoardState, config: RunnableConfig):
    settings = get_settings()
    semaphore = asyncio.Semaphore(max(1, settings.agent_concurrency))
    phase = "challenge"
    await emit_progress(config, "phase_started", phase, "Executive challenge round started.")
    async def run(role):
        other_views = "\n\n".join(
            f"--- {other_role} ASSESSMENT ---\n{txt}"
            for other_role, txt in state["assessments"].items()
            if other_role != role
        )
        user = (
            f"BOARD AGENDA: {state['agenda']}\n\nOTHER EXECUTIVE ASSESSMENTS:\n{other_views}\n\n"
            "Challenge the other views from your executive mandate. Identify unsupported assumptions, "
            "blind spots, contradictions or risks. Acknowledge strong points. Do not merely repeat "
            "your first assessment."
        )
        async with semaphore:
            await emit_progress(
                config, "agent_started", phase, f"{role} started its challenge review.", role
            )
            try:
                result, provider, model = await call_role(
                    role, EXECUTIVES[role]["prompt"] + "\n\nYou are now in the board challenge round.", user
                )
            except Exception as exc:
                await emit_progress(
                    config, "agent_failed", phase, f"{role} challenge failed: {exc}", role
                )
                raise
            await emit_progress(
                config, "agent_completed", phase, f"{role} completed its challenge review.", role
            )
            return role, result, provider, model
    results = await asyncio.gather(*(run(role) for role in EXECUTIVES), return_exceptions=True)
    failures = [result for result in results if isinstance(result, BaseException)]
    if failures:
        raise failures[0]
    critiques, metadata = {}, dict(state.get("provider_metadata", {}))
    for role, result, provider, model in results:
        critiques[role] = result
        metadata[role] = {"provider": provider, "model": model}
    await emit_progress(config, "phase_completed", phase, "Executive challenge round completed.")
    return {"critiques": critiques, "provider_metadata": metadata}

async def synthesize(state: BoardState, config: RunnableConfig):
    phase = "synthesis"
    await emit_progress(config, "phase_started", phase, "Pantheon synthesis started.")
    await emit_progress(
        config, "agent_started", phase, "BOARD started synthesizing the council's findings.", "BOARD"
    )
    assessments = "\n\n".join(f"### {role}\n{txt}" for role, txt in state["assessments"].items())
    critiques = "\n\n".join(f"### {role} challenge\n{txt}" for role, txt in state["critiques"].items())
    user = (
        f"MEETING: {state['title']}\nAGENDA: {state['agenda']}\n"
        f"FOUNDER CONTEXT: {state.get('founder_context', '')}\n\n"
        f"EXECUTIVE ASSESSMENTS:\n{assessments}\n\nCHALLENGE ROUND:\n{critiques}"
    )
    try:
        result, provider, model = await call_role("BOARD", BOARD_SYNTHESIS_PROMPT, user)
    except Exception as exc:
        await emit_progress(
            config, "agent_failed", phase, f"BOARD synthesis failed: {exc}", "BOARD"
        )
        raise
    await emit_progress(
        config, "agent_completed", phase, "BOARD completed the Pantheon synthesis.", "BOARD"
    )
    await emit_progress(config, "phase_completed", phase, "Pantheon synthesis completed.")
    return {
        "recommendation": result,
        "rationale": "See the board synthesis for rationale, agreement and proposed next actions.",
        "dissent": "See the board synthesis for material dissent and unresolved questions.",
        "provider_metadata": {**state.get("provider_metadata", {}), "BOARD": {"provider": provider, "model": model}},
    }

def build_board_graph():
    graph = StateGraph(BoardState)
    graph.add_node("independent_assessments", assess)
    graph.add_node("challenge_round", challenge)
    graph.add_node("board_synthesis", synthesize)
    graph.set_entry_point("independent_assessments")
    graph.add_edge("independent_assessments", "challenge_round")
    graph.add_edge("challenge_round", "board_synthesis")
    graph.add_edge("board_synthesis", END)
    return graph.compile()

board_graph = build_board_graph()
