"""The plugin gallery. Every entry is the service's own official address or package, and is added with one click.

sign: "" needs nothing, "browser" signs in on the service's own page, "key" needs an access key from the service."""
from __future__ import annotations

from typing import Any

GROUPS = ["Search and knowledge", "Tasks and notes", "Files and design", "Travel, food and shopping", "Websites and business", "Coding", "On this PC"]


def _web(group: int, name: str, url: str, about: str, sign: str = "") -> dict[str, Any]:
    return {"name": name, "group": GROUPS[group], "about": about, "transport": "http", "url": url, "sign": sign}


def _pc(name: str, about: str, *args: str) -> dict[str, Any]:
    return {"name": name, "group": GROUPS[6], "about": about, "transport": "stdio", "command": "npx", "args": ["-y", *args], "sign": ""}


CATALOG: list[dict[str, Any]] = [
    _web(0, "Exa web search", "https://mcp.exa.ai/mcp", "Searches the web and reads pages."),
    _web(0, "Hugging Face", "https://huggingface.co/mcp", "Finds AI models, data sets and apps."),
    _web(0, "Open Targets", "https://mcp.platform.opentargets.org/mcp", "Research data about genes, diseases and medicines."),
    _web(0, "CoinGecko", "https://mcp.api.coingecko.com/mcp", "Prices and facts about cryptocurrencies."),
    _web(0, "Readwise", "https://mcp2.readwise.io/mcp", "Your saved articles and highlights.", "browser"),
    _web(0, "Raindrop", "https://api.raindrop.io/rest/v2/ai/mcp", "Your bookmarks.", "browser"),
    _web(1, "Notion", "https://mcp.notion.com/mcp", "Reads and writes your pages and databases.", "browser"),
    _web(1, "Todoist", "https://ai.todoist.net/mcp", "Your to-do lists.", "browser"),
    _web(1, "TickTick", "https://mcp.ticktick.com", "Your tasks and habits.", "browser"),
    _web(1, "Linear", "https://mcp.linear.app/mcp", "Issues and projects.", "browser"),
    _web(1, "Jira and Confluence", "https://mcp.atlassian.com/v1/mcp", "Work items and pages from Atlassian.", "browser"),
    _web(1, "ClickUp", "https://mcp.clickup.com/mcp", "Tasks, documents and goals.", "browser"),
    _web(1, "monday.com", "https://mcp.monday.com/mcp", "Boards and items.", "browser"),
    _web(1, "Airtable", "https://mcp.airtable.com/mcp", "Your bases and records.", "browser"),
    _web(1, "Calendly", "https://mcp.calendly.com", "Your meetings and booking pages.", "browser"),
    _web(1, "Cal.com", "https://mcp.cal.com/mcp", "Your bookings and free times.", "browser"),
    _web(1, "Granola", "https://mcp.granola.ai/mcp", "Notes from your meetings.", "browser"),
    _web(1, "Fireflies", "https://api.fireflies.ai/mcp", "Transcripts of your meetings.", "browser"),
    _web(2, "Excalidraw", "https://mcp.excalidraw.com/mcp", "Draws sketches and diagrams."),
    _web(2, "Dropbox", "https://mcp.dropbox.com/mcp", "Finds and reads your files.", "browser"),
    _web(2, "Gamma", "https://mcp.gamma.app/mcp", "Makes presentations and documents.", "browser"),
    _web(2, "Miro", "https://mcp.miro.com", "Your whiteboards.", "browser"),
    _web(2, "Mermaid Chart", "https://mcp.mermaidchart.com/mcp", "Makes flow charts and diagrams.", "browser"),
    _web(2, "Cloudinary", "https://asset-management.mcp.cloudinary.com/mcp", "Your pictures and videos.", "browser"),
    _web(2, "Replicate", "https://mcp.replicate.com/mcp", "Runs AI models for pictures, video and sound. Replicate bills you for them.", "browser"),
    _web(3, "Kiwi flights", "https://mcp.kiwi.com", "Finds flights."),
    _web(3, "trivago", "https://mcp.trivago.com/mcp", "Finds hotels and compares their prices."),
    _web(3, "Peek", "https://mcp.peek.com", "Finds tours and things to do."),
    _web(3, "Instacart", "https://mcp.instacart.com/mcp", "Turns recipes into shopping lists."),
    _web(4, "Zapier", "https://mcp.zapier.com/api/v1/connect", "Connects thousands of other apps through your Zapier account.", "browser"),
    _web(4, "Wix", "https://mcp.wix.com/mcp", "Your Wix websites.", "browser"),
    _web(4, "Webflow", "https://mcp.webflow.com/mcp", "Your Webflow websites.", "browser"),
    _web(4, "Buffer", "https://mcp.buffer.com/mcp", "Plans posts for your social media.", "browser"),
    _web(4, "Klaviyo", "https://mcp.klaviyo.com/mcp", "Email campaigns and their results.", "browser"),
    _web(4, "Intercom", "https://mcp.intercom.com/mcp", "Talks with your customers.", "browser"),
    _web(4, "Find a Domain", "https://api.findadomain.dev/mcp", "Checks whether a web address is still free."),
    _web(5, "GitHub", "https://api.githubcopilot.com/mcp/", "Your code, issues and pull requests.", "key"),
    _web(5, "Context7", "https://mcp.context7.com/mcp", "Current instructions for thousands of code libraries."),
    _web(5, "DeepWiki", "https://mcp.deepwiki.com/mcp", "Explains any public project on GitHub."),
    _web(5, "Code search", "https://mcp.grep.app", "Finds examples in a million public projects."),
    _web(5, "GitMCP", "https://gitmcp.io/docs", "Reads the instructions of public GitHub projects."),
    _web(5, "Microsoft Learn", "https://learn.microsoft.com/api/mcp", "Microsoft's official instructions."),
    _web(5, "OpenAI docs", "https://developers.openai.com/mcp", "OpenAI's official instructions."),
    _web(5, "AWS docs", "https://knowledge-mcp.global.api.aws", "Amazon's official cloud instructions."),
    _web(5, "Cloudflare docs", "https://docs.mcp.cloudflare.com/mcp", "Cloudflare's official instructions."),
    _web(5, "Svelte", "https://mcp.svelte.dev/mcp", "Instructions and checks for Svelte."),
    _web(5, "Astro", "https://mcp.docs.astro.build/mcp", "Instructions for Astro websites."),
    _web(5, "Cloudflare", "https://bindings.mcp.cloudflare.com/mcp", "Your Cloudflare projects.", "browser"),
    _web(5, "Netlify", "https://netlify-mcp.netlify.app/mcp", "Puts websites online.", "browser"),
    _web(5, "Railway", "https://mcp.railway.com", "Runs your servers.", "browser"),
    _web(5, "Supabase", "https://mcp.supabase.com/mcp", "Your databases and sign-ins.", "browser"),
    _web(5, "Neon", "https://mcp.neon.tech/mcp", "Your Postgres databases.", "browser"),
    _web(5, "Prisma", "https://mcp.prisma.io/mcp", "Your Prisma databases.", "browser"),
    _web(5, "Sentry", "https://mcp.sentry.dev/mcp", "Errors in your apps.", "browser"),
    _web(5, "PostHog", "https://mcp.posthog.com/mcp", "How people use your apps.", "browser"),
    _pc("Browser automation", "Opens pages, clicks and fills in forms in a separate browser (Playwright).", "@playwright/mcp@latest"),
    _pc("Chrome tools", "Tests web pages in Chrome and finds what makes them slow.", "chrome-devtools-mcp@latest"),
    _pc("Files", "Extra file tools, limited to the workspace folder.", "@modelcontextprotocol/server-filesystem", "{workspace}"),
    _pc("Knowledge graph", "A structured memory your AIs can ask.", "@modelcontextprotocol/server-memory"),
    _pc("Step by step thinking", "Helps an AI split hard problems into steps.", "@modelcontextprotocol/server-sequential-thinking"),
]
