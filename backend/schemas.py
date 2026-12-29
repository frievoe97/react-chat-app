from typing import Literal
from pydantic import BaseModel, Field, ConfigDict

class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

class Register(Input):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[a-zA-Z0-9_.-]+$")
    display_name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=10, max_length=128)

class Login(Input):
    username: str = Field(max_length=32)
    password: str = Field(max_length=128)

class Keys(Input):
    public_key: str = Field(min_length=100, max_length=40000)
    encrypted_private_key: str = Field(min_length=100, max_length=60000)

class Profile(Input):
    display_name: str = Field(min_length=1, max_length=100)
    show_presence: bool = True

class NewChat(Input):
    kind: Literal["direct", "group"]
    name: str | None = Field(default=None, max_length=100)
    member_ids: list[int] = Field(default_factory=list, max_length=49)

class AddMember(Input):
    user_id: int

class Role(Input):
    role: Literal["admin", "member"]

class Rename(Input):
    name: str = Field(min_length=1, max_length=100)

class Send(Input):
    client_id: str = Field(min_length=8, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    revision: int = Field(ge=1)
    ciphertext: str = Field(min_length=100, max_length=400000)
    attachment: str | None = Field(default=None, max_length=13000000)
    reply_to_id: int | None = None

class Edit(Input):
    revision: int = Field(ge=1)
    ciphertext: str = Field(min_length=100, max_length=400000)

class Receipt(Input):
    message_id: int
    read: bool = False

class React(Input):
    emoji: Literal["👍", "❤️", "😂", "😮", "😢", "🎉"]
    active: bool

class PushKeys(Input):
    p256dh: str = Field(min_length=60, max_length=200)
    auth: str = Field(min_length=12, max_length=100)

class Push(Input):
    endpoint: str = Field(min_length=20, max_length=1500)
    keys: PushKeys

class DeleteAccount(Input):
    password: str = Field(max_length=128)
