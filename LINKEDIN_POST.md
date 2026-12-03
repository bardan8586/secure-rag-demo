# LinkedIn post draft

You can't ask the AI to decide who sees what.

I built a small internal assistant for a made-up company to test this. Four users: an engineer, an HR manager, a finance analyst and a contractor. Same chatbot, different access.

With authorization off, the engineer asks "What do engineers get paid?" and the bot quotes her manager's salary from the HR salary review. Similarity search has no idea who is asking.

With it on, every retrieved document is checked against the user's relationships (ReBAC, using SpiceDB) before the prompt is built. Same question, and the salary file never reaches the model. The UI shows why each document was allowed or blocked.

I also added an attack mode: prompt injection, pretending to be HR, an instruction hidden inside a document, and keyword stuffing. A risk analyst node catches the loud ones but a politely worded request slips past it. The permission check still stops all five, because it uses the logged-in user and ignores what the prompt claims. The model can't leak what it never sees.

Stack: Python, FastAPI, LangGraph, SpiceDB, fastembed. Runs free with no API key.

Demo: [link]
Code: [GitHub link]

Inspired by the AuthZed agentic RAG authorization workshop.

#AI #RAG #Security #Python
