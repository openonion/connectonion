"""Discord API channel types, audit events and permission bits."""

import re

import typer

CHANNEL_TYPES = {
    0: "text", 1: "DM", 2: "voice", 3: "group DM", 4: "category", 5: "announcement",
    10: "announcement thread", 11: "public thread", 12: "private thread",
    13: "stage", 14: "directory", 15: "forum", 16: "media",
}

# https://docs.discord.com/developers/resources/audit-log
AUDIT = {
    1: "GUILD_UPDATE",
    10: "CHANNEL_CREATE",
    11: "CHANNEL_UPDATE",
    12: "CHANNEL_DELETE",
    13: "CHANNEL_OVERWRITE_CREATE",
    14: "CHANNEL_OVERWRITE_UPDATE",
    15: "CHANNEL_OVERWRITE_DELETE",
    16: "CHANNEL_POSITION_UPDATE",
    20: "MEMBER_KICK",
    21: "MEMBER_PRUNE",
    22: "MEMBER_BAN_ADD",
    23: "MEMBER_BAN_REMOVE",
    24: "MEMBER_UPDATE",
    25: "MEMBER_ROLE_UPDATE",
    26: "MEMBER_MOVE",
    27: "MEMBER_DISCONNECT",
    28: "BOT_ADD",
    30: "ROLE_CREATE",
    31: "ROLE_UPDATE",
    32: "ROLE_DELETE",
    33: "ROLE_POSITION_UPDATE",
    40: "INVITE_CREATE",
    41: "INVITE_UPDATE",
    42: "INVITE_DELETE",
    50: "WEBHOOK_CREATE",
    51: "WEBHOOK_UPDATE",
    52: "WEBHOOK_DELETE",
    60: "EMOJI_CREATE",
    61: "EMOJI_UPDATE",
    62: "EMOJI_DELETE",
    72: "MESSAGE_DELETE",
    73: "MESSAGE_BULK_DELETE",
    74: "MESSAGE_PIN",
    75: "MESSAGE_UNPIN",
    80: "INTEGRATION_CREATE",
    81: "INTEGRATION_UPDATE",
    82: "INTEGRATION_DELETE",
    83: "STAGE_INSTANCE_CREATE",
    84: "STAGE_INSTANCE_UPDATE",
    85: "STAGE_INSTANCE_DELETE",
    90: "STICKER_CREATE",
    91: "STICKER_UPDATE",
    92: "STICKER_DELETE",
    100: "GUILD_SCHEDULED_EVENT_CREATE",
    101: "GUILD_SCHEDULED_EVENT_UPDATE",
    102: "GUILD_SCHEDULED_EVENT_DELETE",
    110: "THREAD_CREATE",
    111: "THREAD_UPDATE",
    112: "THREAD_DELETE",
    121: "APPLICATION_COMMAND_PERMISSION_UPDATE",
    130: "SOUNDBOARD_SOUND_CREATE",
    131: "SOUNDBOARD_SOUND_UPDATE",
    132: "SOUNDBOARD_SOUND_DELETE",
    140: "AUTO_MODERATION_RULE_CREATE",
    141: "AUTO_MODERATION_RULE_UPDATE",
    142: "AUTO_MODERATION_RULE_DELETE",
    143: "AUTO_MODERATION_BLOCK_MESSAGE",
    144: "AUTO_MODERATION_FLAG_TO_CHANNEL",
    145: "AUTO_MODERATION_USER_COMMUNICATION_DISABLED",
    146: "AUTO_MODERATION_QUARANTINE_USER",
    150: "CREATOR_MONETIZATION_REQUEST_CREATED",
    151: "CREATOR_MONETIZATION_TERMS_ACCEPTED",
    163: "ONBOARDING_PROMPT_CREATE",
    164: "ONBOARDING_PROMPT_UPDATE",
    165: "ONBOARDING_PROMPT_DELETE",
    166: "ONBOARDING_CREATE",
    167: "ONBOARDING_UPDATE",
    190: "HOME_SETTINGS_CREATE",
    191: "HOME_SETTINGS_UPDATE",
    192: "VOICE_CHANNEL_STATUS_CREATE",
    193: "VOICE_CHANNEL_STATUS_DELETE",
}

# https://docs.discord.com/developers/topics/permissions
FLAGS = {
    "CREATE_INSTANT_INVITE": 1 << 0,
    "KICK_MEMBERS": 1 << 1,
    "BAN_MEMBERS": 1 << 2,
    "ADMINISTRATOR": 1 << 3,
    "MANAGE_CHANNELS": 1 << 4,
    "MANAGE_GUILD": 1 << 5,
    "ADD_REACTIONS": 1 << 6,
    "VIEW_AUDIT_LOG": 1 << 7,
    "PRIORITY_SPEAKER": 1 << 8,
    "STREAM": 1 << 9,
    "VIEW_CHANNEL": 1 << 10,
    "SEND_MESSAGES": 1 << 11,
    "SEND_TTS_MESSAGES": 1 << 12,
    "MANAGE_MESSAGES": 1 << 13,
    "EMBED_LINKS": 1 << 14,
    "ATTACH_FILES": 1 << 15,
    "READ_MESSAGE_HISTORY": 1 << 16,
    "MENTION_EVERYONE": 1 << 17,
    "USE_EXTERNAL_EMOJIS": 1 << 18,
    "VIEW_GUILD_INSIGHTS": 1 << 19,
    "CONNECT": 1 << 20,
    "SPEAK": 1 << 21,
    "MUTE_MEMBERS": 1 << 22,
    "DEAFEN_MEMBERS": 1 << 23,
    "MOVE_MEMBERS": 1 << 24,
    "USE_VAD": 1 << 25,
    "CHANGE_NICKNAME": 1 << 26,
    "MANAGE_NICKNAMES": 1 << 27,
    "MANAGE_ROLES": 1 << 28,
    "MANAGE_WEBHOOKS": 1 << 29,
    "MANAGE_GUILD_EXPRESSIONS": 1 << 30,
    "USE_APPLICATION_COMMANDS": 1 << 31,
    "REQUEST_TO_SPEAK": 1 << 32,
    "MANAGE_EVENTS": 1 << 33,
    "MANAGE_THREADS": 1 << 34,
    "CREATE_PUBLIC_THREADS": 1 << 35,
    "CREATE_PRIVATE_THREADS": 1 << 36,
    "USE_EXTERNAL_STICKERS": 1 << 37,
    "SEND_MESSAGES_IN_THREADS": 1 << 38,
    "USE_EMBEDDED_ACTIVITIES": 1 << 39,
    "MODERATE_MEMBERS": 1 << 40,
    "VIEW_CREATOR_MONETIZATION_ANALYTICS": 1 << 41,
    "USE_SOUNDBOARD": 1 << 42,
    "CREATE_GUILD_EXPRESSIONS": 1 << 43,
    "CREATE_EVENTS": 1 << 44,
    "USE_EXTERNAL_SOUNDS": 1 << 45,
    "SEND_VOICE_MESSAGES": 1 << 46,
    "SET_VOICE_CHANNEL_STATUS": 1 << 48,
    "SEND_POLLS": 1 << 49,
    "USE_EXTERNAL_APPS": 1 << 50,
    "PIN_MESSAGES": 1 << 51,
    "BYPASS_SLOWMODE": 1 << 52,
}


def permission_names(bits):
    return [name for name, mask in FLAGS.items() if int(bits) & mask]


def permissions(value):
    if re.fullmatch("[0-9]{1,20}", value) and int(value) < 2**64:
        return int(value)
    bits = 0
    for name in value.upper().split(","):
        if name.strip() not in FLAGS:
            raise typer.BadParameter("Use comma-separated permission names or an unsigned decimal bitfield.")
        bits |= FLAGS[name.strip()]
    return bits
