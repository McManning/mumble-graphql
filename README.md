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
  parent # Null for the root channel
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

Look up a single server, channel, or connected user. Each returns `null` if it
doesn't exist; `channel` and `user` return a `NOT_FOUND` error if the server
doesn't exist.

```graphql
query Lookups {
  server(id: "1") {
    id
    isRunning
  }
  channel(serverId: "1", id: "3") {
    ...ChannelFragment
  }
  user(serverId: "1", sessionId: "2") {
    ...UserFragment
  }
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

Mutations that change a server, channel, or user return the updated object, so
you can select the fields you need. Action-only mutations (sending messages,
kicking, removing, listening) return `true`.

```graphql
mutation UpdateWelcomeMessage {
  updateWelcomeMessage(serverId: "1", text: "Welcome to my server!") {
    welcomeMessage
  }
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
  setUserState(
    serverId: "1"
    input: {
      id: "2" # Session ID of the user, not registered ID
      suppress: false
    }
  ) {
    id
    suppress
  }
}

mutation UpdateChannel {
  # Rename a channel and/or set its description (comment/tooltip).
  # Only the fields you pass are changed; omit one to leave it as-is.
  updateChannel(
    serverId: "1"
    channelId: "3"
    name: "chasebot - busy"
    description: "Answering a question from Alice..."
  ) {
    id
    name
    description
  }
}

mutation KickUser {
  kickUser(serverId: "1", sessionId: "2", reason: "spam")
}

mutation AddChannel {
  # Returns the new channel.
  addChannel(serverId: "1", name: "temp-room", parentId: "0") {
    id
    name
  }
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

Each subscription takes optional filter arguments; omit them to receive every event:

- `textMessage(serverId, channelId)`: `channelId` matches messages sent to that channel directly or to a channel tree rooted at it. A message sent to a parent's tree does not match its subchannels.
- `userChange(serverId, sessionId)`
- `channelChange(serverId, channelId)`

Every event has a `timestamp`: when this API received it, in UTC.

`textMessage` includes messages sent through this API's `sendMessage` and `sendChannelMessage` mutations, with a null `user`. Messages that other tools send directly over Ice (e.g. bots calling `Server.sendMessage`) **do not appear**: Murmur only reports messages typed by connected clients to Ice callbacks. To see bot messages in the subscription, have those bots send through this API.

```graphql
# A user or the server sends a message to one or more channels or directly to other users
subscription TextMessage {
  textMessage(serverId: "1") {
    text
    serverId
    timestamp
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
    timestamp
    user {
      ...UserFragment
    }
  }
}
```

#### Context actions

`contextAction` adds an entry to Mumble clients' menus and sends an event every time someone clicks it. The entry exists only while the subscription is open: closing it (or the GraphQL client disconnecting) removes the entry from every client. Users who connect later get the entry too, and it is re-added if the bridge reconnects to Ice.

- `contexts`: which menus show the entry. Pick one or more:
  - `SERVER`: the **Server** menu in the client's main menu bar.
  - `CHANNEL`: a channel's right-click menu.
  - `USER`: a user's right-click menu.

  Where entries appear is up to the Mumble client. Older clients also had User and Channel menus in the menu bar that showed `CHANNEL` and `USER` entries. Murmur's Ice interface only offers these three contexts, so the bridge can't add new top-level menus or place entries anywhere else.
- `userIds`, `usernames`, `groups`: optional restrictions. A user sees the entry if they match **any** restriction given. With none given, everyone sees it.
  - `usernames` is case-insensitive. Unregistered users can choose any unregistered name, so prefer `userIds` or `groups` for anything sensitive.
  - `groups` are the groups defined in the root channel's ACL, and only include registered users. Membership is checked when a user connects (or when the subscription starts), so group changes apply from the user's next connection.

Mumble doesn't check permissions for context actions. Restrictions only control who sees the entry, so check `user` before doing anything sensitive. A click gets no reply in the client; use `sendMessage` if the user should get feedback.

```graphql
subscription Summon {
  contextAction(
    serverId: "1"
    action: "summon"
    text: "Summon to my channel"
    contexts: [USER]
    groups: ["admin"]
    userIds: ["42"]
  ) {
    action
    serverId
    timestamp
    user { id userId name channel } # Who clicked
    targetSessionId                 # Set for USER menus
    targetUser { id name }          # Null if they have since left
    targetChannelId                 # Set for CHANNEL menus
    targetChannel { id name }
  }
}
```
