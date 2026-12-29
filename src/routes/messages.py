from fastapi import APIRouter,status,Depends,HTTPException,Request,BackgroundTasks,UploadFile,File
from fastapi.responses import StreamingResponse
from db.database import get_db
from sqlalchemy.ext.asyncio import AsyncSession
from services.message_service import MessageService
from models.schemas.messages_routes_schema import SendMessages,GetMessages,MessageResponse,SendVoiceMessages
from dotenv import load_dotenv
load_dotenv()
messages_router=APIRouter(prefix="/messages",tags=["messages"])


@messages_router.post("/send/message",response_model=MessageResponse,status_code=status.HTTP_200_OK)
async def send_messages(data:SendMessages,request:Request,background_tasks:BackgroundTasks,
                         db:AsyncSession=Depends(get_db),):
    agents=request.app.state.agents
    service=MessageService(db=db,customer_id=data.customer_id,conversation_id=data.conversation_id,agents=agents)
    result=await service.send_message(content=data.content,background_tasks=background_tasks)
    return result

@messages_router.post("/send/message/stream",status_code=status.HTTP_200_OK)
async def send_messages_stream(data:SendMessages,request:Request,background_tasks:BackgroundTasks,
                               db:AsyncSession=Depends(get_db),):
    agents=request.app.state.agents
    service=MessageService(db=db,customer_id=data.customer_id,conversation_id=data.conversation_id,agents=agents)
    return StreamingResponse(
        service.send_message_stream(content=data.content,background_tasks=background_tasks),
        media_type="text/event-stream"
    )

@messages_router.post("/send/voice/stream",status_code=status.HTTP_200_OK)
async def send_voice_messages_stream(request:Request,background_tasks:BackgroundTasks,
                                     audio:UploadFile=File(...),data:SendVoiceMessages=Depends(),
                                     db:AsyncSession=Depends(get_db),):
    whisper=request.app.state.whisper
    try:
        content=await whisper.transcribe(audio=audio)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error)
        )

    agents=request.app.state.agents
    service=MessageService(db=db,customer_id=data.customer_id,conversation_id=data.conversation_id,agents=agents)
    return StreamingResponse(
        service.send_voice_message_stream(content=content,background_tasks=background_tasks),
        media_type="text/event-stream"
    )

@messages_router.get("/messages",response_model=list[MessageResponse],status_code=status.HTTP_200_OK)
async def get_messages_info(request:Request,
                            info:GetMessages=Depends(),
                            db:AsyncSession=Depends(get_db)):
    
    agents=request.app.state.agents
    service=MessageService(db=db,conversation_id=info.conversation_id,agents=agents)
    result=await service.get_messages(info=info)
    if result is None:
        raise HTTPException(
            status_code=404,
            detail="company not found"
        )
    return result


