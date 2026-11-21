## Usage

## API

Optional HTTP Basic auth is available. Set both `GRAPHQL_BASIC_AUTH_USER` and
`GRAPHQL_BASIC_AUTH_PASSWORD` to require credentials on every request, including
the subscription WebSocket. Leave either unset to keep the API open. For
anything beyond a shared credential, put a reverse proxy in front.

### Tests

```sh
python -m unittest discover -s tests
```

The auth tests need only `starlette` (already in `requirements.txt`) and the
stdlib; they do not require a running Mumble/Ice server.

### Queries

```graphql
query GetServers {
  servers {
    id
    isRunning

    # All connected users
    users {
      ...UserFragment
    }

    # All channels as a flat list
    channels {
      ...ChannelFragment
    }
  }
}

fragment ChannelFragment on Channel {
  id
  name
  parent
  links
  description
  temporary
  position
}

fragment UserFragment on User {
  id
  userId
  name
  comment
  channel
  mute
  selfMute
  deaf
  selfDeaf
  suppress
  recording

  # Connection info
  onlineSecs
  idleSecs
  bytesPerSec

  # Client info
  os
  osVersion
  version
  release
}
```

Server info, user id/name resolution, and listener queries:

```graphql
query ServerInfo {
  # Murmur software version.
  version {
    major
    minor
    patch
    text
  }
  # Uptime in seconds.
  serverUptime(serverId: "1")
}

query ResolveUsers {
  # Registered user IDs -> names.
  userNames(serverId: "1", ids: ["3", "5"]) {
    userId
    name
  }
  # Names -> registered user IDs.
  userIds(serverId: "1", names: ["alice", "bob"]) {
    userId
    name
  }
}

query Listeners {
  isListening(serverId: "1", userId: "3", channelId: "4")
  listeningChannels(serverId: "1", userId: "3")
  listeningUsers(serverId: "1", channelId: "4")
}
```

### Mutations

```graphql
mutation UpdateWelcomeMessage {
  updateWelcomeMessage(serverId: "1", text: "Welcome to my server!")
}

mutation SendMessageToChannel {
  sendChannelMessage(
    serverId: "1"
    channelId: "3"
    text: "Hey guys!"
    tree: false
  )
}

mutation SuppressUser {
  userState(
    serverId: "1"
    input: {
      id: "2" # Session ID of the user, not registered ID
      suppress: false
    }
  )
}

mutation UpdateChannel {
  # Rename a channel and/or set its description (comment/tooltip).
  # Only the fields you pass are changed; omit one to leave it as-is.
  updateChannel(
    serverId: "1"
    channelId: "3"
    name: "chasebot - busy"
    description: "Answering a question from Alice..."
  )
}

mutation KickUser {
  kickUser(serverId: "1", sessionId: "2", reason: "spam")
}

mutation AddChannel {
  # Returns the new channel's ID.
  addChannel(serverId: "1", name: "temp-room", parentId: "0")
}

mutation RemoveChannel {
  removeChannel(serverId: "1", channelId: "7")
}

mutation SendWelcome {
  # Re-send the welcome message to registered user IDs.
  sendWelcomeMessage(serverId: "1", userIds: ["3", "5"])
}

mutation StartListening {
  # Registered user listens to a channel without joining it.
  startListening(serverId: "1", userId: "3", channelId: "4")
}

mutation StopListening {
  stopListening(serverId: "1", userId: "3", channelId: "4")
}
```

### Subscriptions

Subscriptions are against all servers simultaneously. Subscriptions will stay connected even if a Mumble server is stopped or restarted.

`textMessage` includes messages sent through this API's `sendMessage` and `sendChannelMessage` mutations, with a null `user`. Messages that other tools send directly over Ice (e.g. bots calling `Server.sendMessage`) **do not appear**: Murmur only reports messages typed by connected clients to Ice callbacks. To see bot messages in the subscription, have those bots send through this API.

```graphql
# A user or the server sends a message to one or more channels or directly to other users
subscription TextMessage {
  textMessage {
    text
    serverId
    # Sender. `user.id` is the sender's session ID, which also
    # identifies anonymous users (whose `userId` is -1).
    # Null when the server sent the message (see above).
    user {
      id
      userId
      name
    }
    channelIds # Recipient channels
    treeIds    # Recipient channel trees (channel + all subchannels)
    sessionIds # Recipient sessions (direct messages)
  }
}

# User (dis)connects, changes channel, changes muted/deafened state,
# starts/stops recording, changes comment, etc.
# State timers (idleSecs, onlineSecs) are not considered.
subscription UserChange {
  userChange {
    changeType # CONNECTED, DISCONNECTED, STATE_CHANGED
    serverId
    user {
      ...UserFragment
    }
  }
}
```
