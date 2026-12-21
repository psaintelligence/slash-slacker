from pydantic import BaseModel, Field


class SlashSlackerRequest(BaseModel):
    """
    The parsed request from the slash command.
    """

    token: str = Field(repr=False)
    team_id: str
    team_domain: str
    enterprise_id: str | None = None
    enterprise_name: str | None = None
    channel_id: str
    channel_name: str
    user_id: str
    user_name: str
    command: str
    text: str | None = None
    response_url: str
    trigger_id: str
    api_app_id: str
