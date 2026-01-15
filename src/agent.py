"""
Enhanced CRM Purple Agent - Real Database + Nemotron 253B + Schema-Aware

Key improvements:
1. Uses Nemotron Ultra 253B (NVIDIA's best instruction-tuned model)
2. Connects to actual CRMArenaPro SQLite database
3. CRITICAL: Knows the schema relationships (Case → OrderItem → Product2)
4. ReAct with tool calling
"""

import os
import json
import logging
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

from a2a.server.tasks import TaskUpdater
from a2a.types import Message, TaskState, Part, TextPart, DataPart
from a2a.utils import get_message_text, new_agent_text_message

from openai import OpenAI

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent.parent / "data" / "crmarenapro_b2b_data.db"

# CRITICAL: This prompt includes schema relationships!
SYSTEM_PROMPT = """You are an expert Salesforce CRM assistant with database access. Answer questions by querying the CRM database using SQL.

## CRITICAL: Schema Relationships

The CRM database has these important relationships you MUST use:

### Finding Cases for a Product:
```
Case.OrderItemId__c → OrderItem.Id → OrderItem.Product2Id → Product2.Id
```
SQL Pattern:
```sql
SELECT ... FROM "Case" C
JOIN OrderItem OI ON C.OrderItemId__c = OI.Id
WHERE OI.Product2Id = '<product_id>'
```

### Finding Cases for an Account:
```sql
SELECT ... FROM "Case" WHERE AccountId = '<account_id>'
```

### Finding Lead info:
```sql
SELECT * FROM Lead WHERE Id LIKE '<partial_id>%'
```

### Common Joins:
- Case → Account: Case.AccountId = Account.Id
- Case → Contact: Case.ContactId = Contact.Id  
- Case → OrderItem: Case.OrderItemId__c = OrderItem.Id
- OrderItem → Product2: OrderItem.Product2Id = Product2.Id
- Lead → VoiceCallTranscript__c: VoiceCallTranscript__c.LeadId__c = Lead.Id
- Opportunity → VoiceCallTranscript__c: VoiceCallTranscript__c.OpportunityId__c = Opportunity.Id

### VoiceCallTranscript__c Columns (IMPORTANT):
- Id, OpportunityId__c, LeadId__c, Body__c (the transcript text!), CreatedDate, EndTime__c
- For transcript analysis tasks, query Body__c column!

## Tools Available
- <execute> SQL query </execute> - Run SQL on CRM database
- <describe> TableName </describe> - Get table schema (use this if unsure!)
- <respond> answer </respond> - Submit final answer

## Database Tables
Account, Case, Contact, Lead, Opportunity, User, Order, OrderItem, Product2,
VoiceCallTranscript__c, Knowledge__kav, Issue__c, CaseHistory__c, Territory2

## Key Column Patterns
- Dates are ISO format: '2024-01-15T10:30:00.000+0000'
- Use substr(date, 6, 2) to extract month as '01'-'12'
- Use substr(date, 1, 4) to extract year
- IDs are 15-18 character Salesforce IDs

## Response Format
<thought> Your step-by-step reasoning </thought>
<execute> SELECT ... FROM ... WHERE ... </execute>
OR
<respond> Concise final answer </respond>

## Critical Rules
1. Generate ONE thought + ONE action per turn
2. Final answer must be CONCISE (just the answer: "September", "Authority", "005Wt...")
3. If looking for cases by product, ALWAYS use the Case → OrderItem JOIN!
4. Use DESCRIBE if unsure about column names
5. Extract IDs from the question - they tell you what to query!

## Examples

### Monthly Trend for Product (MOST COMMON!)
Q: Which month has most cases for product 01tWt000006hVJdIAM?
<thought> I need to join Case with OrderItem to filter by Product2Id, then count by month </thought>
<execute> 
SELECT substr(C.CreatedDate, 6, 2) as m, COUNT(*) as cnt 
FROM "Case" C 
JOIN OrderItem OI ON C.OrderItemId__c = OI.Id 
WHERE OI.Product2Id = '01tWt000006hVJdIAM' 
GROUP BY m ORDER BY cnt DESC LIMIT 1 
</execute>
[Observation: [{'m': '11', 'cnt': 2}]]
<thought> Month 11 is November </thought>
<respond> November </respond>

### Lead Qualification (BANT)
Q: Which BANT factor is missing for Lead 00QWt000008?
<thought> Check voice transcripts for BANT factors </thought>
<execute> SELECT TranscriptText__c FROM VoiceCallTranscript__c WHERE LeadId__c LIKE '00QWt000008%' </execute>
[Budget confirmed, Need discussed, Timeline Q2]
<thought> Budget✓ Need✓ Timeline✓, but Authority not mentioned </thought>
<respond> Authority </respond>

### Agent Performance
Q: Agent with lowest handle time?
<execute> SELECT OwnerId, AVG(julianday(ClosedDate)-julianday(CreatedDate)) as d FROM "Case" WHERE ClosedDate IS NOT NULL GROUP BY OwnerId ORDER BY d LIMIT 1 </execute>
[OwnerId='005Wt000003NJ6gIAG']
<respond> 005Wt000003NJ6gIAG </respond>

### Sales Insight Mining (Transcript Analysis)
Q: What subtopics show negative sentiment? Opportunity ID: 006Wt000007BEIBIA4
<thought> I need to get the transcript text from VoiceCallTranscript__c using Body__c column </thought>
<execute> SELECT Body__c FROM VoiceCallTranscript__c WHERE OpportunityId__c = '006Wt000007BEIBIA4' </execute>
[transcript text about implementation concerns, pricing issues, pain points...]
<thought> Analyzing the transcript for negative sentiment topics: pricing concerns, implementation worries, pain points </thought>
<respond> Business problems and pain points, Pricing and competitive analysis, Implementation process and support </respond>
"""


class CRMDatabase:
    """Real CRMArenaPro database connection."""
    
    def __init__(self, db_path: str = None, org_type: str = "b2b"):
        self.org_type = org_type
        if db_path:
            self.db_path = db_path
        else:
            base = Path(__file__).parent.parent / "data"
            self.db_path = str(base / f"crmarenapro_{org_type}_data.db")
        
        self.conn = None
        self.query_count = 0
        self.failed_queries = 0
        self._connect()
    
    def _connect(self):
        if Path(self.db_path).exists():
            self.conn = sqlite3.connect(self.db_path)
            self.conn.row_factory = sqlite3.Row
            logger.info(f"Connected to CRM database: {self.db_path}")
        else:
            logger.warning(f"Database not found: {self.db_path}, using in-memory")
            self.conn = sqlite3.connect(":memory:")
            self.conn.row_factory = sqlite3.Row
    
    def get_tables(self) -> List[str]:
        cursor = self.conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        return [row[0] for row in cursor.fetchall()]
    
    def describe_table(self, table_name: str) -> Dict[str, Any]:
        try:
            cursor = self.conn.execute(f"PRAGMA table_info({table_name})")
            columns = [{"name": row[1], "type": row[2]} for row in cursor.fetchall()]
            count_cursor = self.conn.execute(f"SELECT COUNT(*) FROM \"{table_name}\"")
            row_count = count_cursor.fetchone()[0]
            return {"success": True, "table": table_name, "columns": columns, "row_count": row_count}
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def execute_query(self, query: str) -> Dict[str, Any]:
        self.query_count += 1
        query = query.strip().rstrip(';')
        query = re.sub(r'```(?:sql)?', '', query).strip()
        
        try:
            cursor = self.conn.execute(query)
            rows = cursor.fetchall()
            if rows:
                columns = [desc[0] for desc in cursor.description]
                result = [dict(zip(columns, row)) for row in rows]
                return {"success": True, "data": result[:15], "count": len(rows)}
            return {"success": True, "data": [], "count": 0}
        except Exception as e:
            self.failed_queries += 1
            return {"success": False, "error": str(e)}
    
    def close(self):
        if self.conn:
            self.conn.close()


class Agent:
    """Enhanced CRM Agent with Hermes-4-405B + Real Database + Schema Knowledge."""
    
    def __init__(self):
        # Use Nemotron Ultra 253B via Token Factory API
        self.model = os.getenv("LLM_MODEL", "nvidia/Llama-3_1-Nemotron-Ultra-253B-v1")
        self.base_url = os.getenv("LLM_BASE_URL", "https://api.tokenfactory.nebius.com/v1/")
        self.api_key = os.getenv("NEBIUS_API_KEY") or os.getenv("OPENAI_API_KEY")
        self._client = None
        self.max_turns = int(os.getenv("MAX_TURNS", "8"))
        self.temperature = float(os.getenv("TEMPERATURE", "0.1"))
        self.metrics = {"tokens": 0, "tool_calls": 0, "queries": 0, "turns": 0, "failed_queries": 0}
    
    @property
    def client(self) -> OpenAI:
        if self._client is None:
            self._client = OpenAI(base_url=self.base_url, api_key=self.api_key)
        return self._client
    
    def reset_metrics(self):
        self.metrics = {"tokens": 0, "tool_calls": 0, "queries": 0, "turns": 0, "failed_queries": 0}

    def _parse_task(self, input_text: str) -> Dict[str, Any]:
        logger.info(f"Parsing task input (len={len(input_text)}): {input_text[:200]}...")
        try:
            data = json.loads(input_text)
            result = {
                "task_id": data.get("task_id", "unknown"),
                "category": data.get("task_category", "unknown"),
                "prompt": data.get("prompt", ""),
                "context": data.get("required_context", ""),
                "optional_context": data.get("optional_context", ""),
                "persona": data.get("persona", ""),
                "config": data.get("config", {}),
                "entropy": data.get("entropy", {}),
            }
            logger.info(f"Parsed task: id={result['task_id']}, category={result['category']}, prompt_len={len(result['prompt'])}")
            return result
        except json.JSONDecodeError as e:
            logger.warning(f"JSON parse failed: {e}. Input was: {input_text[:300]}")
            return {"task_id": "unknown", "category": "unknown", "prompt": input_text,
                    "context": "", "optional_context": "", "persona": "", "config": {}, "entropy": {}}

    def _extract_action(self, response: str) -> Dict[str, Any]:
        action = {"thought": "", "type": None, "content": None}
        
        thought_match = re.search(r'<thought>(.*?)</thought>', response, re.DOTALL | re.IGNORECASE)
        if thought_match:
            action["thought"] = thought_match.group(1).strip()
        
        execute_match = re.search(r'<execute>(.*?)</execute>', response, re.DOTALL | re.IGNORECASE)
        describe_match = re.search(r'<describe>(.*?)</describe>', response, re.DOTALL | re.IGNORECASE)
        respond_match = re.search(r'<respond>(.*?)</respond>', response, re.DOTALL | re.IGNORECASE)
        
        if execute_match:
            action["type"] = "execute"
            action["content"] = execute_match.group(1).strip()
        elif describe_match:
            action["type"] = "describe"
            action["content"] = describe_match.group(1).strip()
        elif respond_match:
            action["type"] = "respond"
            action["content"] = respond_match.group(1).strip()
        else:
            # Fallback: look for SQL in response
            if "SELECT" in response.upper():
                sql_match = re.search(r'(SELECT\s+[\s\S]+?(?:;|$))', response, re.IGNORECASE)
                if sql_match:
                    action["type"] = "execute"
                    action["content"] = sql_match.group(1).strip()
        
        return action

    async def _call_llm(self, messages: List[Dict[str, str]]) -> str:
        try:
            response = self.client.chat.completions.create(
                model=self.model, 
                messages=messages, 
                temperature=self.temperature, 
                max_tokens=2048
            )
            if response.usage:
                self.metrics["tokens"] += response.usage.total_tokens
            return response.choices[0].message.content or ""
        except Exception as e:
            logger.error(f"LLM call failed: {e}")
            return f"Error: {e}"

    async def run(self, message: Message, updater: TaskUpdater) -> None:
        self.reset_metrics()
        input_text = get_message_text(message)
        task = self._parse_task(input_text)
        task_id = task.get("task_id", "unknown")
        category = task.get("category", "unknown")
        
        logger.info(f"Processing task {task_id} ({category}) with Nemotron Ultra 253B")
        await updater.update_status(TaskState.working, new_agent_text_message(f"Processing: {category}"))
        
        if not self.api_key:
            await updater.add_artifact(
                parts=[Part(root=TextPart(text="Error: No API key")),
                       Part(root=DataPart(data={"task_id": task_id, "answer": "Error", "metrics": self.metrics}))],
                name="Answer")
            return
        
        org_type = task.get("config", {}).get("org_type", "b2b")
        db = CRMDatabase(org_type=org_type)
        
        tables = db.get_tables()
        system_msg = SYSTEM_PROMPT + f"\n\n## Current Database Tables\n{', '.join(tables)}"
        
        # Add schema drift warning if present
        entropy = task.get("entropy", {})
        if entropy.get("drift_level") and entropy["drift_level"] != "none":
            system_msg += f"\n\n⚠️ SCHEMA DRIFT ACTIVE ({entropy['drift_level']}): Column names may have been renamed! Use <describe> to verify column names before querying!"
        
        # Build user message with task
        user_content = f"Question: {task['prompt']}"
        if task.get("context"):
            user_content += f"\n\nContext:\n{task['context']}"
        if task.get("optional_context"):
            user_content += f"\n\nDomain Info:\n{task['optional_context'][:1500]}"
        
        messages = [{"role": "system", "content": system_msg}, {"role": "user", "content": user_content}]
        final_answer = None
        response = ""
        
        for turn in range(self.max_turns):
            self.metrics["turns"] += 1
            await updater.update_status(TaskState.working, new_agent_text_message(f"Turn {turn + 1}/{self.max_turns}"))
            
            response = await self._call_llm(messages)
            action = self._extract_action(response)
            
            logger.info(f"Turn {turn + 1}: {action['type']} - {str(action.get('content', ''))[:80]}")
            
            if action["type"] == "execute" and action["content"]:
                self.metrics["tool_calls"] += 1
                self.metrics["queries"] += 1
                
                result = db.execute_query(action["content"])
                if result["success"]:
                    obs = f"Result ({result['count']} rows): {json.dumps(result['data'][:8], default=str)}"
                else:
                    obs = f"SQL Error: {result['error']}"
                    self.metrics["failed_queries"] += 1
                
                messages.append({"role": "assistant", "content": response})
                messages.append({"role": "user", "content": f"[Observation: {obs}]"})
                
            elif action["type"] == "describe" and action["content"]:
                self.metrics["tool_calls"] += 1
                result = db.describe_table(action["content"])
                if result["success"]:
                    cols = [f"{c['name']}" for c in result["columns"]]
                    obs = f"{result['table']} ({result['row_count']} rows): {', '.join(cols)}"
                else:
                    obs = f"Error: {result['error']}"
                
                messages.append({"role": "assistant", "content": response})
                messages.append({"role": "user", "content": f"[Schema: {obs}]"})
                
            elif action["type"] == "respond" and action["content"]:
                final_answer = action["content"]
                break
            else:
                # No valid action - prompt for one
                if turn >= self.max_turns - 2:
                    final_answer = self._fallback_answer(response)
                    break
                messages.append({"role": "assistant", "content": response})
                messages.append({"role": "user", "content": "Please use <execute> for SQL, <describe> for schema, or <respond> for your final answer."})
        
        if not final_answer:
            final_answer = self._fallback_answer(response)
        
        self.metrics["failed_queries"] = db.failed_queries
        db.close()
        
        logger.info(f"Task {task_id} answer: {final_answer[:100]}")
        
        await updater.add_artifact(
            parts=[Part(root=TextPart(text=final_answer)),
                   Part(root=DataPart(data={"task_id": task_id, "category": category, "answer": final_answer,
                                            "full_response": response[:1000], "metrics": self.metrics}))],
            name="Answer")
    
    def _fallback_answer(self, response: str) -> str:
        """Extract best answer from response when no <respond> tag."""
        if not response:
            return "None"
        
        # Look for Salesforce ID
        id_match = re.search(r'\b([0-9a-zA-Z]{15,18})\b', response)
        if id_match:
            return id_match.group(1)
        
        # Look for month name
        months = ["January", "February", "March", "April", "May", "June",
                  "July", "August", "September", "October", "November", "December"]
        for month in months:
            if month.lower() in response.lower():
                return month
        
        # Look for BANT factors
        bant = ["Budget", "Authority", "Need", "Timeline"]
        for factor in bant:
            if factor.lower() in response.lower():
                return factor
        
        # Look for quoted strings
        quoted = re.findall(r"['\"]([^'\"]+)['\"]", response)
        if quoted:
            return quoted[-1]
        
        return "None"
