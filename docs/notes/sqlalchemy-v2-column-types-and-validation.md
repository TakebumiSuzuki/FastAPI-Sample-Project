# SQLAlchemy 2.0 のカラム定義・型推論・実行時エラー（PostgreSQL 編）

PostgreSQL（ドライバは `psycopg`）を使用する場合を前提に、SQLAlchemy 2.0 におけるカラム定義の型情報の役割、型推論の仕組み、および実行時の型検証・エラー発生タイミングをまとめたメモ。

---

## 1. カラム定義における左辺と右辺の役割

SQLAlchemy 2.0 では、左辺の Python 型注釈を **SSOT（信頼できる唯一の情報源）** として扱い、右辺には Python 型だけでは表現できない DB の物理制約のみを記述する。

```mermaid
flowchart LR
    subgraph L["左辺: Python型 (Mapped[T])"]
        L1["エディタ補完・静的型検査"]
        L2["NULL許容 (T | None)"]
        L3["型推論の基準 (SSOT)"]
    end
    subgraph R["右辺: DB側のカラム設定 (mapped_column)"]
        R1["主キー (primary_key=True)"]
        R2["既定値 (server_default)"]
        R3["物理的な長さ・精度 (String(50), Numeric(10, 2))"]
    end
    L -->|自動推論| R
```

### 役割分担

| 記述箇所 | 役割 | 主な指定項目 |
|---|---|---|
| 左辺 (`Mapped[T]`) | Python 側の型注釈・型推論の入力 | 型（`int`, `str`, `datetime` 等）、NULL 許容（`T \| None`） |
| 右辺 (`mapped_column()`) | DB スキーマ定義・物理制約 | `primary_key`, `ForeignKey`, `unique`, `server_default`, 物理型指定 |

- **基本原則**: 右辺の型指定は原則省略し、左辺の型から自動推論させる。
- **右辺に型を書くケース**: 文字数制限（`String(50)`）や小数の精度（`Numeric(10, 2)`）、特定の DB 型（`BigInteger`）など、Python の型表現を超える物理制約が必要な場合のみ指定する。

---

## 2. 型推論の仕組みと集約（`Annotated` + `type_annotation_map`）

### 推論の解決順序

1. `Mapped[X]` から `Optional` / `| None` を剥がして基本型を取り出す（`| None` があれば `nullable=True`、なければ `NOT NULL`）。
2. `Base` クラスに定義された `type_annotation_map`（カスタム対応表）を検索する。
3. なければ SQLAlchemy デフォルトの対応表（`int` → `Integer`, `str` → `String` 等）で解決する。
4. ※ 右辺の `mapped_column(Type)` で型が明示された場合は、右辺が優先される。

### 型定義の集約

プロジェクト全体で共通する制約（例: 50文字の文字列、タイムゾーン付き日時）は、`Annotated` と `type_annotation_map` で `Base` に集約する。

```python
from datetime import datetime
from typing import Annotated
from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

str50 = Annotated[str, "str50"]  # 通常の str と区別するための目印

class Base(DeclarativeBase):
    type_annotation_map = {
        str50: String(50),
        datetime: DateTime(timezone=True),
    }

class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str50]                  # VARCHAR(50) NOT NULL
    email: Mapped[str50 | None]          # VARCHAR(50) NULL
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
```

※ SQLAlchemy の `DateTime` はデフォルトが `timezone=False` なため、PostgreSQL でタイムゾーン付き（`TIMESTAMP WITH TIME ZONE`）にするには `timezone=True` を明示的に書く必要がある。

---

## 3. 実行時の型検証とエラー発生の仕組み

### 代入時は検証されない

Python の型注釈は実行時には強制力を持たず、モデル属性への代入時点ではエラーにならない。
上の `User` で言えば、`created_at` は `Mapped[datetime]` と宣言されているが、

```python
user.created_at = "not-a-date"   # 文字列。ここでは何も起きない
```

と代入しても、この行は素通りする。値の変換や DB 側での検証が走るのは、**`flush()`（`commit()` を含む SQL 発行時）** のタイミングとなる。

### エラーの種類と発生場所

`commit()` を呼んでから PostgreSQL に行が書き込まれるまでには、3人の登場人物が順に仕事をする。
エラーはそれぞれの段階で別の例外として出るため、例外名を見ればどこで失敗したかが大体分かる。

上の `user.created_at = "not-a-date"` の例では、SQLAlchemy は変換せず素通り（`DateTime` に `bind_processor` がない）、`psycopg` も `str` のまま送信し、最後の PostgreSQL が日時として解釈できず **`DataError`** になる。

```text
[属性代入: user.created_at = "not-a-date"]
      │ (代入時は素通り。Python は注釈をチェックしない)
      ▼
session.commit()
      │
┌─────┴───────────────────────────────────────────────────┐
│ ① SQLAlchemy（まだ Python の中。通信していない）          │
│                                                          │
│  1. 変更されたオブジェクトを調べる                        │
│     セッションが預かっているオブジェクトを見て、           │
│     INSERT / UPDATE / DELETE する行を決める              │
│                                                          │
│  2. SQL 文を組み立てる                                    │
│     "INSERT INTO users (created_at) VALUES (%(created_at)s)"
│     値が入る位置には目印を書き、実際の値は別に持っておく   │
│                                                          │
│  3. bind_processor                                       │
│     型に処理が設定されていれば、値を検証・変換する         │
│     失敗した場合 ──> StatementError                       │
│                                                          │
│  4. SQL 文と値を psycopg に渡す                           │
└─────┬───────────────────────────────────────────────────┘
┌─────┴───────────────────────────────────────────────────┐
│ ② psycopg（PostgreSQL と通信するドライバ）                │
│                                                          │
│  5. 目印の書き方を PostgreSQL の書き方に直す              │
│     %(created_at)s ──> $1                                │
│                                                          │
│  6. 値を PostgreSQL が読める形に変換する                  │
│     変換方法が用意されていない Python 型                  │
│                                 ──> ProgrammingError     │
│                                                          │
│  7. SQL 文と値を、別々に送信する                          │
└─────┬───────────────────────────────────────────────────┘
┌─────┴───────────────────────────────────────────────────┐
│ ③ PostgreSQL サーバ                                      │
│                                                          │
│  8. SQL 文を解析する                                      │
│  9. 値を $1 に入れて実行する                              │
│     値の形式・範囲が列の型に合わない ──> DataError        │
│     別の型として送られ列の型と衝突   ──> ProgrammingError │
│     NOT NULL / UNIQUE / FK / CHECK 違反                  │
│                                 ──> IntegrityError       │
│ 10. COMMIT                                               │
└──────────────────────────────────────────────────────────┘
```

| 例外の種類 | 出る場所 | 主な原因 |
|---|---|---|
| `StatementError` | ① SQLAlchemy（Python 側） | `bind_processor` での検証・変換失敗（例：`Boolean` 列に文字列） |
| `ProgrammingError` | ② psycopg / ③ PostgreSQL | ドライバが変換できない Python 型、または DB 側での型不一致 |
| `DataError` | ③ PostgreSQL | 値の形式・範囲が列の型に合わない（例：日時列に `"not-a-date"`） |
| `IntegrityError` | ③ PostgreSQL | 制約違反（NOT NULL、主キー/ユニーク重複、外部キー、CHECK） |

※ 型の取り違え自体は `IntegrityError` ではなく、`StatementError` / `ProgrammingError` / `DataError` のいずれかになる。

### `bind_processor` の有無は型によって違う

3番の `bind_processor` は「Python の値をドライバへ渡す前に検証・変換する」処理だが、PostgreSQL + psycopg では型によって有無が異なる。

- **処理なし（`None`）**: `Integer` / `String` / `DateTime` / `Numeric` などは `psycopg` がそのまま扱えるため、SQLAlchemy 側では変換せずそのまま渡す。
- **処理あり**: `Boolean`（`None` / `True` / `False` / `1` / `0` 以外を弾き `bool` に変換）、`JSONB`（`psycopg` 用のラッパーで包む）、`Enum`（Python の `Enum` を文字列に変換）などは、SQLAlchemy 側の処理を通る。

### 型の不一致が素通りする場合もある

Python 上で型注釈と違う値を代入しても、PostgreSQL が列の型として解釈できる形式であればエラーにならず保存される。たとえば `Mapped[datetime]` の列に `"2020-01-01"` を代入した場合、`bind_processor` は素通りし、PostgreSQL も有効な日時として受け入れる。

Python の型として厳密に弾きたい場合は、`@validates` やアプリケーション層のバリデーションで明示的に検証する必要がある。
