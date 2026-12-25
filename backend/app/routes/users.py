from typing import Annotated

from fastapi import Body, Cookie, Depends, HTTPException, Response
from fastapi.routing import APIRouter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, create_refresh_token
from app.crud import user as crud_user
from app.deps import get_db_session, get_user
from app.models import User
from app.schemas import Token, UserCreate, UserLogin, UserPublic

router = APIRouter(prefix="/users", tags=["users"])


@router.post("", response_model=UserPublic, status_code=201)
async def register_user(
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    user_in: Annotated[UserCreate, Body()],
):
    new_user = await crud_user.create_user(
        db_session=db_session,
        user_in=user_in,
    )
    return new_user


@router.post("/login", response_model=Token)
async def login_user(
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    # OAuth2PasswordRequestForm というのも使うことはできるが、ここでは不使用とする。
    login_in: Annotated[UserLogin, Body()],
    response: Response,
) -> dict:
    # 以下は DB に Login情報を保存する処理ではなく「メールアドレスで検索してパスワードを
    # 照合する処理なので、引数を個別に渡す形がプロジェクト全体と一貫しています。
    user = await crud_user.authenticate_user(
        db_session=db_session,
        email=login_in.email,
        password=login_in.password,
    )
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Incorrect email or password",
        )
    # subは文字列にする必要がある。
    access_token = create_access_token(
        data={"sub": str(user.id), "email": user.email},
    )
    refresh_token = create_refresh_token(
        data={"sub": str(user.id), "email": user.email},
    )
    await crud_user.register_refresh_token(
        db_session=db_session,
        user_id=user.id,
        refresh_token=refresh_token,
    )

    # SameSite は、すでに Lax がデフォルトとして Starletに実装ずみ。samesite 引数で
    # samesite= のように別の値に設定も可能。また、httponly のデフォルト値は、False。
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        path="/users",
    )
    return {"access_token": access_token}


# PCでログアウトしたときにスマホやタブレットまで全て強制ログアウトされると
# 使い勝手が悪いため、以下のような通常のログアウト（POST /users/logout）は
# 操作した端末の Cookie（refresh_token）だけを無効化する。
# 全端末ログアウト（user_id指定での一括無効化）は、パスワード変更時や
# すべての端末からログアウトするという専用ボタンとして別枠で用意するのが定石。
@router.post("/logout", status_code=204, dependencies=[Depends(get_user)])
async def logout_user(
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    response: Response,
    # 引数名そのままの refresh_token というキーで Cookie から値を取り出す。
    refresh_token: Annotated[str | None, Cookie()] = None,
) -> None:
    # サーバーは Cookie を直接消せないため、同じ名前・path で期限切れ(Max-Age=0)の
    # Cookie を送り、ブラウザに上書き→即削除させる。path が違うと別物扱いで消えない。
    response.delete_cookie("refresh_token", path="/users")
    if refresh_token:
        await crud_user.revoke_refresh_token(
            db_session=db_session, refresh_token=refresh_token
        )


# refreshでは、POSTメソッドで、ペイロード空、status_code=200 にするのが通常。
@router.post("/refresh", status_code=200, response_model=Token)
async def refresh_tokens(
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    response: Response,
    # | None がないと、422のエラーとして処理されるが、401のエラーとして
    # 処理したいので、一旦 Noneとして関数を実行させるようにしている。
    refresh_token: Annotated[str | None, Cookie()] = None,
) -> dict[str, str]:
    new_access_token, new_refresh_token = await crud_user.reissue_tokens(
        db_session=db_session,
        refresh_token=refresh_token,
    )
    response.set_cookie(
        key="refresh_token",
        value=new_refresh_token,
        httponly=True,
        path="/users",
    )
    return {"access_token": new_access_token}
