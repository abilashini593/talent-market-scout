"""Assemble and compile the Talent Market Scout LangGraph StateGraph."""

from typing import Optional
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.store.memory import InMemoryStore

from app.graph.edges import (
    route_after_clarity,
    route_after_collect,
    route_after_plan,
    route_fetch_tools,
)
from app.graph.nodes import (
    analyse_batch_node,
    approve_plan_pause_node,
    broaden_search_node,
    clarify_pause_node,
    collect_and_dedupe_node,
    evaluate_clarity_node,
    fetch_agent_node,
    fetch_tools_node,
    generate_brief_node,
    init_fetch_node,
    intake_node,
    merge_and_stats_node,
    plan_search_node,
)
from app.schemas.state import ScoutState


def build_scout_graph(
    checkpointer: Optional[MemorySaver] = None,
    store: Optional[InMemoryStore] = None,
):
    """Build and compile the Talent Market Scout StateGraph with checkpointer & optional store."""
    builder = StateGraph(ScoutState)

    builder.add_node("intake", intake_node)
    builder.add_node("evaluate_clarity", evaluate_clarity_node)
    builder.add_node("clarify_pause", clarify_pause_node)
    builder.add_node("plan_search", plan_search_node)
    builder.add_node("approve_plan_pause", approve_plan_pause_node)
    builder.add_node("init_fetch", init_fetch_node)
    builder.add_node("fetch_agent", fetch_agent_node)
    builder.add_node("fetch_tools", fetch_tools_node)
    builder.add_node("collect_and_dedupe", collect_and_dedupe_node)
    builder.add_node("broaden_search", broaden_search_node)
    builder.add_node("analyse_batch", analyse_batch_node)
    builder.add_node("merge_and_stats", merge_and_stats_node)
    builder.add_node("generate_brief", generate_brief_node)

    # Step 1 -> Step 2 clarity gate
    builder.add_edge(START, "intake")
    builder.add_edge("intake", "evaluate_clarity")
    builder.add_conditional_edges(
        "evaluate_clarity",
        route_after_clarity,
        {
            "clarify_pause": "clarify_pause",
            "plan_search": "plan_search",
        },
    )
    builder.add_edge("clarify_pause", "plan_search")

    # Optional second HITL pause for search plan approval
    builder.add_conditional_edges(
        "plan_search",
        route_after_plan,
        {
            "approve_plan_pause": "approve_plan_pause",
            "init_fetch": "init_fetch",
        },
    )
    builder.add_edge("approve_plan_pause", "init_fetch")

    # Step 3 ToolNode calling loop: fetch_agent -> fetch_tools -> fetch_agent -> collect_and_dedupe
    builder.add_edge("init_fetch", "fetch_agent")
    builder.add_conditional_edges(
        "fetch_agent",
        route_fetch_tools,
        {
            "fetch_tools": "fetch_tools",
            "collect_and_dedupe": "collect_and_dedupe",
        },
    )
    builder.add_edge("fetch_tools", "fetch_agent")

    # Step 3 retry decision & Step 4 parallel Send batch analysis
    builder.add_conditional_edges(
        "collect_and_dedupe",
        route_after_collect,
    )
    builder.add_edge("broaden_search", "fetch_agent")
    builder.add_edge("analyse_batch", "merge_and_stats")

    # Step 5 Brief generation
    builder.add_edge("merge_and_stats", "generate_brief")
    builder.add_edge("generate_brief", END)

    memory = checkpointer if checkpointer is not None else MemorySaver()
    mem_store = store if store is not None else InMemoryStore()
    return builder.compile(checkpointer=memory, store=mem_store)
