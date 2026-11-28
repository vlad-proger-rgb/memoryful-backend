from fastapi import APIRouter

from . import chat_models, chats, completions, model_preferences, usage

router = APIRouter(prefix="/ai")
router.include_router(chats.router)
router.include_router(completions.router)
router.include_router(chat_models.router)
router.include_router(model_preferences.router)
router.include_router(usage.router)
