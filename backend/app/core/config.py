from functools import lru_cache

from pydantic import EmailStr, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


# インスタンス化のタイミングで、裏で python-dotenv (の dotenv_values 関数) が .env を
# パース＆辞書化し、(OS環境変数に書き込むことはしないが、)既に設定済みの OS環境変数などと
# メモリ上でマージ。そして、それを使って、Pydantic が型変換とバリデーションをする。
# ちなみに、env_file の値は実行時の cwd 基準
# なお、load_dotenv() 関数を使った単体使用時のような親ディレクトリへの探索はしない。
# 値の優先順位は、
# ① インスタンス化時の引数注入（Settings(database_url="...") など）
# ② OSの環境変数（os.environ）
# ③ .env ファイルの値
# ④ クラス定義内のフィールドのデフォルト値（app_name = "FastAPI App" など）
# ちなみに pydantic_settings はデフォルトで大文字・小文字を区別しない。
class Settings(BaseSettings):
    # 以下を書かないと、.env を一切探さず、設定済みのOSの環境変数とデフォルト値だけを見るようになる
    model_config = SettingsConfigDict(env_file=".env")

    app_name: str = "FastAPI App"  # main.pyで使われている
    items_per_user: int = 50  # このアプリでは未使用

    database_url: str
    admin_email: EmailStr

    # 以下の4つはすべて JWT のための設定値
    secret_key: str = Field(min_length=32)
    algorithm: str = "HS256"  # 署名アルゴリズム
    access_token_expire_minutes: int = 10
    refresh_token_expire_days: int = 30


# API リクエストのたびに Settings() を呼ぶと、毎回インスタンス化をすることになり、
# その度に .env のパースやバリデーションが走ってしまう。キャッシュすることで
# 初回に作成した 1つのインスタンスをアプリ全体で使い回す（シングルトン化する）
# lru_cache でも、より新しい cache を使っても、どちらでも良い。


# 関数(callable)として定義しているので、テスト時には、
# Depends(get_settings) としてエンドポイントに注入できる。
# また、環境変数を差し替えて再読み込みしたい場合には、get_settings.cache_clear()
# を呼ぶことで簡単にキャッシュをリセット可能。
@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
