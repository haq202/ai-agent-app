import logging

from sqlalchemy import func, select

from app.core.roles import ROLE_ADMIN
from app.core.security import hash_password
from app.core.settings import Settings
from app.db.models import Base, User
from app.db.session import SessionLocal, engine

logger = logging.getLogger(__name__)


async def init_db(settings: Settings) -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with SessionLocal() as db:
        count = await db.scalar(select(func.count()).select_from(User))
        if count:
            return
        if not settings.admin_email or not settings.admin_password:
            logger.warning("No users exist and ADMIN_EMAIL/ADMIN_PASSWORD are not set; nobody can log in.")
            return
        db.add(
            User(
                email=settings.admin_email.lower(),
                full_name="Administrator",
                password_hash=hash_password(settings.admin_password),
                role=ROLE_ADMIN,
            )
        )
        await db.commit()
        logger.info("Created bootstrap admin: %s", settings.admin_email)