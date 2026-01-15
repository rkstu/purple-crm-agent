"""
Baseline CRM Purple Agent Server

A2A-compliant Purple Agent for CRM task execution.
Receives tasks from the Entropic CRMArena Green Agent and provides answers.
"""

import argparse
import uvicorn
from dotenv import load_dotenv

load_dotenv()

from a2a.server.apps import A2AStarletteApplication
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentSkill,
)

from executor import Executor


def create_agent_card(card_url: str) -> AgentCard:
    """Create the CRM Purple Agent card."""
    
    skills = [
        AgentSkill(
            id="crm-query",
            name="CRM Database Query",
            description="Query CRM databases using SQL and specialized tools to find information about leads, cases, opportunities, and accounts",
            tags=["crm", "database", "sql", "salesforce"],
            examples=[
                "Find cases for product X",
                "Get lead qualification status",
                "List opportunities by region"
            ]
        ),
        AgentSkill(
            id="crm-analysis",
            name="CRM Data Analysis",
            description="Analyze CRM data to identify trends, patterns, and insights across sales, support, and customer data",
            tags=["analysis", "reasoning", "insights"],
            examples=[
                "Which month has the most cases?",
                "What's the top issue for a product?",
                "Which region has highest conversion?"
            ]
        ),
        AgentSkill(
            id="crm-routing",
            name="Case and Lead Routing",
            description="Determine appropriate routing for cases and leads based on rules and context",
            tags=["routing", "assignment", "workflow"],
            examples=[
                "Route this case to the right team",
                "Qualify this lead using BANT",
                "Assign opportunity to correct rep"
            ]
        ),
    ]
    
    return AgentCard(
        name="Baseline CRM Agent",
        description=(
            "A2A Purple Agent for CRM task execution. Uses ReAct-style reasoning "
            "with LLM and CRM database tools to answer questions about leads, cases, "
            "opportunities, and accounts. Designed to be evaluated by the Entropic "
            "CRMArena Green Agent benchmark."
        ),
        url=card_url,
        version='1.0.0',
        default_input_modes=['text'],
        default_output_modes=['text'],
        capabilities=AgentCapabilities(streaming=True),
        skills=skills
    )


def main():
    parser = argparse.ArgumentParser(description="Run Baseline CRM Purple Agent")
    parser.add_argument("--host", type=str, default="0.0.0.0", help="Host to bind the server")
    parser.add_argument("--port", type=int, default=9010, help="Port to bind the server")
    parser.add_argument("--card-url", type=str, help="URL to advertise in the agent card")
    args = parser.parse_args()

    card_url = args.card_url or f"http://{args.host}:{args.port}/"
    agent_card = create_agent_card(card_url)

    request_handler = DefaultRequestHandler(
        agent_executor=Executor(),
        task_store=InMemoryTaskStore(),
    )
    server = A2AStarletteApplication(
        agent_card=agent_card,
        http_handler=request_handler,
    )
    
    print("=" * 60)
    print("Baseline CRM Purple Agent")
    print("=" * 60)
    print(f"Server: http://{args.host}:{args.port}/")
    print(f"Agent Card: {card_url}")
    print("")
    print("Skills:")
    print("  - CRM Database Query: SQL and specialized tools")
    print("  - CRM Data Analysis: Trends and insights")
    print("  - Case/Lead Routing: Assignment and qualification")
    print("")
    print("LLM: Uses NEBIUS_API_KEY or OPENAI_API_KEY from environment")
    print("=" * 60)
    
    uvicorn.run(server.build(), host=args.host, port=args.port)


if __name__ == '__main__':
    main()
