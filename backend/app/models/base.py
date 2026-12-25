from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# 以下の５種類が制約やインデックスの自動命名のための種類として定義されている。
# 順に、Index, UniqueConstraint, CheckConstraint,
# ForeignKeyConstraint, PrimaryKeyConstraint
# これらは、mysql でも postgres でも、カラムオブジェクトとは別に、名前付きの
# オブジェクトとして登録される。デフォルトではこれらの多くの名前はDB側で自動設定される。
# ここでは、以下のように、アプリ側(sqlalchemy側)で命名規則を明示指定している。
# 一方、NOT NULL, VARCHAR(30), name, DEFAULT などはカラム属性。
# また、pkについては、複数のカラムを組み合わせることができるが、その組み合わせ一つが上限。
# これらのルールで作られた名前が DDLの SQL の中に記述され、DBに送られることになる。
# カラムに primary_key=True, index=True, ForeignKey(...), unique=True, などを
# 使うと、自動的に、下で設定した命名規則で作られた名前を使って DDLを送ってくれる。

# column_0_N_name の中の 0_N 部分の意味
# 0〜N が「制約に含まれるすべてのカラム（0番目から最後まで）」を表し、間の _ が
# 「繋ぐときの区切り文字」を意味します。例えば、対象が user_id と role_id の2カラムなら
# user_id_role_id に、1カラムだけならそのまま user_id のように展開されます。
naming_convention = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
# pk にカラム名を入れない理由とカラム情報のありか
# • 名前に不要な理由：1つのテーブルに主キー制約は最大1つしか作れないため、pk_<テーブル名>だけで名前が一意（重複しない状態）になるからです（1テーブルに複数作れる ix や uq等はカラム名を入れないと名前が衝突します）。
# • カラム名の持ち方：PrimaryKeyConstraint オブジェクト自身の中に対象カラムが保持されており、DBに送る SQL でも CONSTRAINT pk_users PRIMARY KEY (id) のように制約名とは別にカラム名が渡されます。


# DeclarativeBase にある、__init_subclass__ の働きで、直接のサブクラスの場合のみ、
# (つまり、DeclarativeBase を直接継承した Base にだけ、)、デフォルトで
# クラス変数 metadata として、自動的に 空の MetaData インスタンスが生成される。または、
# この例の様に、すでに metadata がある場合にはそれをそのまま使うというという挙動をする。
class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=naming_convention)
