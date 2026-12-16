import asyncio

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel

from config import settings
from services import grokbot_news, pipeline, styles

router = APIRouter()


class GenerateRequest(BaseModel):
    style: str | None = None
    all_styles: bool = False
    force: bool = False
    wait: bool = False  # true = block until complete (handy for CLI smoke tests)


@router.get("/styles")
async def get_styles():
    return {"styles": styles.list_styles()}


@router.get("/pipeline")
async def get_pipeline():
    return pipeline.pipeline_status()


async def _from_queue(body: GenerateRequest) -> dict:
    """One plate from the next queue file, or a clear nothing-queued answer."""
    try:
        ready = await grokbot_news.has_unprocessed()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"queue unavailable: {type(e).__name__}")
    if not ready:
        return {
            "started": False,
            "queued": False,
            "waited": body.wait,
            "message": "nothing queued",
        }

    async def _one() -> dict:
        return await pipeline.run_generate(style_id=body.style, force=body.force)

    if body.wait:
        try:
            meta = await _one()
        except grokbot_news.QueueEmpty:
            return {
                "started": False,
                "queued": False,
                "waited": True,
                "message": "nothing queued",
            }
        except RuntimeError as e:
            raise HTTPException(status_code=409, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))
        return {
            "started": True,
            "queued": True,
            "waited": True,
            "message": "plate from the queue",
            "run": meta,
        }

    async def _bg() -> None:
        try:
            await _one()
        except grokbot_news.QueueEmpty:
            return
        except Exception:
            pass

    asyncio.create_task(_bg())
    return {
        "started": True,
        "queued": True,
        "waited": False,
        "current": pipeline.pipeline_status().get("current"),
        "message": "generation started from the queue",
    }


@router.post("/generate")
async def generate(body: GenerateRequest, background: BackgroundTasks):
    if settings.GROKBOT_NEWS_ENABLED and not settings.DRY_RUN:
        return await _from_queue(body)

    if body.all_styles:
        ids = [item["id"] for item in styles.list_styles()]
        try:
            batch = await pipeline.start_style_batch(ids, force=body.force)
        except RuntimeError as e:
            raise HTTPException(status_code=409, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if body.wait:
            await pipeline.wait_batch()
            return {
                "started": True,
                "waited": True,
                "batch": pipeline.pipeline_status().get("batch"),
            }
        return {
            "started": True,
            "waited": False,
            "batch": batch,
            "message": f"queued {len(ids)} types — one plate each",
        }

    try:
        styles.get_style(body.style)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if body.wait:
        try:
            meta = await pipeline.run_generate(style_id=body.style, force=body.force)
            return {"started": True, "waited": True, "run": meta}
        except RuntimeError as e:
            raise HTTPException(status_code=409, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))

    async def _bg():
        try:
            await pipeline.run_generate(style_id=body.style, force=body.force)
        except Exception:
            pass  # status persisted on disk / pipeline status

    # Fire-and-forget via asyncio so FastAPI can return immediately
    asyncio.create_task(_bg())
    status = pipeline.pipeline_status()
    return {
        "started": True,
        "waited": False,
        "current": status.get("current"),
        "message": "generation started — poll /api/pipeline or /api/gallery",
    }
