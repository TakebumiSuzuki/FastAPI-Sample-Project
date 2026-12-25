# SQLAlchemy の Mapped / InstrumentedAttribute と Python のデスクリプタ

## はじめに：そもそも何が起きているのか？

SQLAlchemy（ORM＝"DB のテーブルと Python のクラスを対応づける仕組み"）でテーブルのモデルを書くと、一見すると不思議なことが起きます。

```python
class User(Base):
    __tablename__ = "users"
    name: Mapped[str] = mapped_column()
```

同じ `name` なのに、**呼び出し方によってまったく別のものが返ってくる**のです。

- **インスタンスから呼ぶ（`user.name`）** → `"Alice"` のような**ただの文字列（`str`）**が返る
- **クラスから呼ぶ（`User.name`）** → `User.name == "Alice"` のように **SQL の検索条件を作れる内部オブジェクト（`InstrumentedAttribute`）** が返る

これを見ると、「`user` の中に `Mapped` という箱（プロキシ）があって、その中に `"Alice"` という実際の値が包まれているのかな？」と想像しがちです。

しかし、**実際はそうではありません**。

- `"Alice"` という**実際の値**は、何にも包まれずそのまま各インスタンス（`user`）側に保存されています。
- 一方、クラス側（`User.name`）には、**アクセスを仲介する「窓口」となるオブジェクト（`InstrumentedAttribute`）が1個だけ**置かれています。
- 私たちが `User.name` や `user.name` を読み書きするたび、Python がこの窓口を必ず経由するようになっており、**「クラスから呼ばれたか、インスタンスから呼ばれたか」に応じて窓口が返すものを切り替えている**のです。

そして、この「属性へのアクセスを窓口に仲介させる」仕組みは SQLAlchemy 独自の魔法ではなく、**Python に元から備わっている「デスクリプタ」という標準機能**を使って実現されています。

```
【全体像：2つの仕組みの組み合わせ】

  ① Python の標準機能（デスクリプタ）
     「. で読む」「= で書く」「del で消す」のデフォルト挙動を差し替える仕組み

  ② SQLAlchemy の仕掛け（クラス定義時の自動差し替え）
     User クラス定義完了時に __init_subclass__ がフィールドを集め、
     各クラス変数（User.name など）に独自デスクリプタを配置する
```

以下、土台となる Python 側の仕組みから順に、全体の流れを整理します。
（※メタクラスや `Base.metadata` / `Base.registry` などのクラス定義フックの全体像は [metaclass-declarativebase.md](./metaclass-declarativebase.md) を参照。ここではモデル内の各属性に起きる仕組みを掘り下げます。）

---

## 1. そもそも「デスクリプタ」とは何か（Python の純粋な機能）

Python では通常、オブジェクトの属性（`user.name` の `name` のようなデータ）を操作すると、デフォルトの振る舞いが決まっています。

- `user.name`（`.` で取得）→ インスタンスが持つ値をそのまま返す
- `user.name = "Alice"`（`=` で代入）→ インスタンスに値をそのまま保存する
- `del user.name`（`del` で削除）→ インスタンスから値を消す

しかしプログラムを書いていると、「取得時に値を加工したい」「代入時に値を検証したい」「書き換えられたことを記録したい」など、**このデフォルトの動きをカスタムしたい場面**が出てきます。そのために Python が言語仕様として用意しているのが**デスクリプタ（descriptor）**です。

- **言葉の意味**：英語の `describe`（記述する）が語源で、Python の公式用語として「属性の取得・代入・削除の振る舞いを記述したオブジェクト」を指します。
- **作り方**：親クラスに書いて継承させるのではなく、**デスクリプタ専用の別クラス**に次の特殊メソッドを定義し、そのインスタンスを対象クラスの**クラス変数**（クラス本体に直接書く変数）として代入します。
  - `__get__`：取得時
  - `__set__`：代入時
  - `__delete__`：削除時

```python
class MyDescriptor:
    def __get__(self, instance, owner): ...
    def __set__(self, instance, value): ...

class User:
    name = MyDescriptor()  # ← クラス変数にインスタンスを1個だけ代入する
```

ここで重要な性質が3つあります。

1. **「値を包む箱」ではなく「処理（窓口）」である**
   `MyDescriptor()` は `User` クラスの**クラス変数（`name` など）1つにつき1個だけ**作られ、全インスタンスで共有されます。もしこの中に `"Alice"` のような値を包んでしまうと、`user1` と `user2` で同じ1つの値を共有して壊れてしまいます。そのため、実際の値は各インスタンス側にそれぞれ保存し、デスクリプタ自体は「アクセスされたときに動く処理」＝ **computed property（アクセス時に処理を実行して値を返すプロパティ）や関数に近い窓口**として動きます。

2. **クラス経由とインスタンス経由の両方を受け取れる**
   `__get__(self, instance, owner)` は呼び出し方によって引数 `instance` の中身が変わる仕様です。
   - `user.name`（インスタンス経由）→ `instance` 引数に `user` が渡される
   - `User.name`（クラス経由）→ `instance` 引数に `None` が渡される

   つまり、クラス経由とインスタンス経由の出し分けは別の特殊な機能ではなく、`__get__` の中で `instance` が `None` かどうかを判定しているだけです。

3. **インスタンス変数より常に優先される**
   普通のクラス変数なら、同名のインスタンス変数があるときはインスタンス側が直接見られます。しかし Python には**「`__get__` と `__set__` の両方を持つデスクリプタは、同名のインスタンス変数より常に優先して呼ばれる」**というルールがあります。そのため、インスタンス側に値が保存されたあとも、読み書きのたびに必ずクラス側のデスクリプタを経由します。

---

## 2. `@property` デコレータとの関係と、デスクリプタの現在地

- **`@property` の立ち位置**
  普段の開発でちょっとしたゲッター・セッターを書きたいだけのときに、毎回わざわざ `MyDescriptor` のような別クラスを作るのは手間です。そこで Python が純正の既製品として用意しているのが **`@property` デコレータ**です。裏側では Python 組み込みの `property` というデスクリプタクラスが動いており、「デスクリプタを手軽に使える簡易版」と捉えると分かりやすいです。

- **SQLAlchemy との使い分け**
  1つの属性に簡単なゲッター・セッターを付けるだけなら `@property` で十分です。一方、SQLAlchemy のように「クラス経由（`User.name`）なら検索条件を作るためのオブジェクトを返し、インスタンス経由（`user.name`）なら生の値を返し、代入時には変更履歴も記録する」といった複雑な仕組みを全テーブルの全カラムで共通化したい場合は、`@property` ではなく自前のデスクリプタクラスを実装します。

- **古い遺産なのか？**
  いいえ、過去の遺産ではなく**現在の Python の中核を支える現役の機能**です。普段のアプリ開発で自分で `__get__` などを書く機会は多くありませんが、Python 標準の `@property`・`@classmethod`・メソッドの仕組み、Python 3.8 で追加された `functools.cached_property`（計算結果をキャッシュ＝保存して使い回す機能）、そして SQLAlchemy のような ORM の土台として現役で使われています。

---

## 3. SQLAlchemy のクラス定義時に起きていること（フィールド収集〜差し替え）

そもそも私たちがコードに書くのは、次のようなクラス定義だけです。

```python
class User(Base):
    __tablename__ = "users"
    name: Mapped[str] = mapped_column()
```

このクラスが Python に読み込まれた瞬間、裏側では次の流れで `User.name` がデスクリプタに作り替えられます。

```
① クラス定義を実行:  name: Mapped[str] = mapped_column()
                                            │ 返すもの
                                            ▼
                                      MappedColumn（仮の設定書）

② 定義完了の瞬間:    親 DeclarativeBase の __init_subclass__ が自動起動
                     ├─ Mapped[str] から「文字列・NULL不可」などを推論し、MappedColumn 内の Column に反映
                     ├─ 完成した Column を取り出し、Table にまとめて User.__table__ / Base.metadata へ登録
                     ├─ User.name を InstrumentedAttribute に差し替え
                     └─ 役目を終えた MappedColumn 本体は破棄
```

1. **`mapped_column()` はまず仮の設定書を返す**
   `mapped_column()` が直接返すのはデスクリプタではなく、`MappedColumn` という「カラム設定をまとめておく仮の入れ物」です。

2. **`Mapped[str]` は2つの役割を持つ**
   Python の型ヒントは本来、実行前の型チェック用ですが、SQLAlchemy はこれをクラス読み込み時（アプリ起動時など）にも読み取ってカラム定義に活用します。つまり `Mapped[str]` には次の2つの役割があります。
   - **静的解析向け**：型チェッカー（Pylance や Mypy など、実行前に型のミスを検査するツール）に「インスタンス経由なら `str`、クラス経由なら内部オブジェクトになる」と伝える。
   - **実行時向け**：SQLAlchemy が起動時にこの記述を読み取り、「DB のカラムであり、文字列型・NULL 不可である」といったカラム設定を自動推論する材料として使う。

3. **`__init_subclass__` によるフィールド収集と差し替え**
   Python には、親クラスに `__init_subclass__` を書いておくと「その親を継承した子クラスの定義が終わった瞬間に自動で呼ばれる」という仕組みがあります。SQLAlchemy の親クラス `DeclarativeBase` はこれを使って、`User` に書かれた `name` や `email` などのフィールドを自動で収集します。
   - `Mapped[str]` の推論結果（型・NULL 不可など）を `MappedColumn` 内の `Column` に反映して取り出し、それらをまとめた Core の `Table` を `User.__table__` にセットすると同時に、親 `Base` と共有している `Base.metadata` / `Base.registry` へ自動登録します。
   - そして、**クラス変数 `User.name` の中身を `InstrumentedAttribute` に差し替えます**。役目を終えた `MappedColumn` 本体はもう使われないため破棄されます。
   - ※クラス定義が終わった**あと**から属性を追加した場合には、メタクラス `DeclarativeAttributeIntercept` が働いて同様に `InstrumentedAttribute` へ置き換えます。

4. **`InstrumentedAttribute` の正体と言葉の意味**
   差し替えられた `InstrumentedAttribute` は、内部で `Mapped` を継承した子クラスであり、これこそが `__get__` や `__set__` を持つ**デスクリプタ本体**です。`Instrumented` は英語の `instrument`（計器・装置を取り付ける）が由来で、SQLAlchemy では「見た目は普通の Python の属性のまま、裏側に DB 連携や変更監視の仕掛けが組み込まれている状態」を表します。

---

## 4. インスタンス化と読み書きの動き

クラス定義が完了したあと、実際に `User` を使うと次のように動きます。

```
[User クラス]
  User.name = InstrumentedAttribute（クラスに1個だけの窓口）
     │
     ├─ User.name（クラス経由）        ──▶ __get__(instance=None) ──▶ 窓口自身を返す
     ├─ User(name="Alice") / 代入      ──▶ __set__ が割り込む     ──▶ 生の値 "Alice" を user に保存
     └─ user.name（インスタンス経由）  ──▶ __get__(instance=user) ──▶ user から生の値 "Alice" を返す
```

- **そもそもなぜ `__init__` を書かなくてよいのか？**：自分で `__init__` を定義しなくても `User(name="Alice")` のようにカラム名でそのままインスタンス化できるのは、SQLAlchemy の Declarative の仕組みが、キーワード引数（`**kwargs`）を受け取って対応する属性にセットする汎用的な `__init__` を自動で提供しているためです。
- **インスタンスを作るとき（`User(name="Alice")`）**：その自動提供された `__init__` の中で `self.name = "Alice"` が実行されると、クラス変数 `User.name` のデスクリプタ（`__set__`）が間に入り、変更記録などを付けつつ、生の値 `"Alice"` を `user` インスタンス側に保存します。デスクリプタ自体はクラス変数に残ったままです。
- **あとから読み書きするとき（`user.name` / `user.name = "Bob"`）**：前述の「`__get__` と `__set__` の両方を持つデスクリプタが優先される」という Python の仕様により、インスタンス変数を直接見に行かず、毎回必ずクラス側の `InstrumentedAttribute` を経由します。

---

## 5. 静的型チェッカーはどうやって見抜いているのか？

実行時の仕組みは上記の通りですが、コードを実行する前の静的型チェッカー（Pylance や Mypy など）も、「`user.name` は `str` になり、`User.name` は SQL 条件式に使える内部オブジェクトになる」ことを正しく理解できます。

その理由は、**`Mapped`（および親クラスの `ORMDescriptor`）の中に、型チェッカー用の `@overload` 付きの `__get__` 定義が書かれているから**です。

```python
# 型チェッカーに見せている定義のイメージ
class Mapped(Generic[T]):
    @overload
    def __get__(self, instance: object, owner: type) -> T: ...
    # ↑ インスタンスから呼ばれたら T（str など）を返す

    @overload
    def __get__(self, instance: None, owner: type) -> SQLCoreOperations[T]: ...
    # ↑ クラスから呼ばれたら SQL 式に使える内部オブジェクトを返す
```

（※実際の SQLAlchemy のソースでは、`ORMDescriptor` クラスの `if typing.TYPE_CHECKING:` ブロック内でこのように `@overload` が定義されています。）

これにより、型チェッカーは「`Mapped[str]` が付いている属性は、インスタンス経由なら `str`、クラス経由なら SQL の条件式（`User.name == "Alice"` など）に使える型だ」と実行前に見抜くことができます。

---

## まとめ

Python には属性アクセスの挙動を自由に書き換えられる「デスクリプタ」という現役の標準仕様があり、SQLAlchemy はクラス定義完了時に `__init_subclass__` でフィールドを収集して各クラス変数を独自のデスクリプタ `InstrumentedAttribute` に差し替えます。これにより、実際の値は各インスタンスに生で持たせたまま、クラス経由・インスタンス経由すべてのアクセスをこの「仕掛け付きの窓口」1つで仲介しています。
