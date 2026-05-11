from fastapi import FastAPI, HTTPException

from fastapi.middleware.cors import CORSMiddleware

from pydantic import BaseModel

import boto3

import os

from dotenv import load_dotenv

from typing import Optional, List, Dict

import json

import uuid

from datetime import datetime

from pathlib import Path



# Load environment variables

load_dotenv(override=True)



app = FastAPI()



# Configure CORS

origins = os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")

app.add_middleware(

    CORSMiddleware,

    allow_origins=origins,

    allow_credentials=True,

    allow_methods=["*"],

    allow_headers=["*"],

)



# Initialize Bedrock client

bedrock = boto3.client('bedrock-runtime', region_name=os.getenv('AWS_REGION', 'us-east-1'))

MODEL_ID = os.getenv('BEDROCK_MODEL_ID', 'amazon.nova-micro-v1:0')



# S3 Configuration for memory storage
USE_S3 = os.getenv('USE_S3', 'false').lower() == 'true'
S3_BUCKET = os.getenv('S3_BUCKET', '')
if USE_S3:
    s3_client = boto3.client('s3')
else:
    MEMORY_DIR = Path("../memory")
    MEMORY_DIR.mkdir(exist_ok=True)





# Load personality details

def load_personality():

    with open("me.txt", "r", encoding="utf-8") as f:

        return f.read().strip()





PERSONALITY = load_personality()





# Memory functions

def load_conversation(session_id: str) -> List[Dict]:

    """Load conversation history from S3 or file"""

    if USE_S3:
        try:
            response = s3_client.get_object(
                Bucket=S3_BUCKET,
                Key=f"conversations/{session_id}.json"
            )
            return json.loads(response['Body'].read().decode('utf-8'))
        except s3_client.exceptions.NoSuchKey:
            return []
    else:
        file_path = MEMORY_DIR / f"{session_id}.json"
        if file_path.exists():
            with open(file_path, "r", encoding="utf-8") as f:
                return json.load(f)
        return []





def save_conversation(session_id: str, messages: List[Dict]):

    """Save conversation history to S3 or file"""

    if USE_S3:
        s3_client.put_object(
            Bucket=S3_BUCKET,
            Key=f"conversations/{session_id}.json",
            Body=json.dumps(messages, indent=2, ensure_ascii=False),
            ContentType='application/json'
        )
    else:
        file_path = MEMORY_DIR / f"{session_id}.json"
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(messages, f, indent=2, ensure_ascii=False)





# Request/Response models

class ChatRequest(BaseModel):

    message: str

    session_id: Optional[str] = None





class ChatResponse(BaseModel):

    response: str

    session_id: str





@app.get("/")

async def root():

    return {"message": "AI Digital Twin API with Memory"}





@app.get("/health")

async def health_check():

    return {"status": "healthy"}





@app.post("/chat", response_model=ChatResponse)

async def chat(request: ChatRequest):

    try:

        # Generate session ID if not provided

        session_id = request.session_id or str(uuid.uuid4())

        

        # Load conversation history

        conversation = load_conversation(session_id)

        

        # Build messages with history

        messages = [{"role": "system", "content": PERSONALITY}]

        

        # Add conversation history

        for msg in conversation:

            messages.append(msg)

        

        # Add current message

        messages.append({"role": "user", "content": request.message})

        

        # Call Bedrock API

        bedrock_messages = []

        system_prompts = []

        for msg in messages:

            if msg["role"] == "system":

                system_prompts.append({"text": msg["content"]})

            else:

                bedrock_messages.append({

                    "role": msg["role"],

                    "content": [{"text": msg["content"]}]})

        request_body = {

            "messages": bedrock_messages,

            "inferenceConfig": {

                "maxTokens": 2048,

                "temperature": 0.7

            }

        }

        if system_prompts:

            request_body["system"] = system_prompts

        response = bedrock.converse(

            modelId=MODEL_ID,

            **request_body

        )

        assistant_response = response['output']['message']['content'][0]['text']

        

        # Update conversation history

        conversation.append({"role": "user", "content": request.message})

        conversation.append({"role": "assistant", "content": assistant_response})

        

        # Save updated conversation

        save_conversation(session_id, conversation)

        

        return ChatResponse(

            response=assistant_response,

            session_id=session_id

        )



    except Exception as e:

        raise HTTPException(status_code=500, detail=str(e))





@app.get("/sessions")

async def list_sessions():

    """List all conversation sessions"""

    sessions = []
    
    if USE_S3:
        try:
            response = s3_client.list_objects_v2(
                Bucket=S3_BUCKET,
                Prefix="conversations/"
            )
            if 'Contents' in response:
                for obj in response['Contents']:
                    key = obj['Key']
                    if key.endswith('.json'):
                        session_id = key.split('/')[-1].replace('.json', '')
                        obj_response = s3_client.get_object(Bucket=S3_BUCKET, Key=key)
                        conversation = json.loads(obj_response['Body'].read().decode('utf-8'))
                        sessions.append({
                            "session_id": session_id,
                            "message_count": len(conversation),
                            "last_message": conversation[-1]["content"] if conversation else None
                        })
        except Exception as e:
            pass
    else:
        for file_path in MEMORY_DIR.glob("*.json"):
            session_id = file_path.stem
            with open(file_path, "r", encoding="utf-8") as f:
                conversation = json.load(f)
                sessions.append({
                    "session_id": session_id,
                    "message_count": len(conversation),
                    "last_message": conversation[-1]["content"] if conversation else None
                })

    return {"sessions": sessions}





if __name__ == "__main__":

    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)