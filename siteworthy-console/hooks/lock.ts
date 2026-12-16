// Copy of capabilities.lock.json; TestConsoleCapabilitiesLock checks complete equality.
export const LOCK = {
  "engine": "2.1.309",
  "server": {
    "name": "siteworthy",
    "protocol_version": "2025-06-18"
  },
  "tools": [
    "server_overview",
    "container_list",
    "image_list",
    "volume_list",
    "network_list",
    "dokploy_projects",
    "inventory_freshness",
    "host_packages",
    "care_status",
    "selected_operation",
    "care_events"
  ],
  "descriptions_sha256": "d096c87247134229c1122ce8d4620353348f65aa74e1ab9f6437b3ca59f75f3c",
  "package": {
    "name": "siteworthy-console",
    "version": "0.24.0"
  },
  "fixture": {
    "engine": "2.1.309",
    "surfaces": [
      "terminal",
      "desktop"
    ]
  },
  "capabilities": [
    "console.read",
    "context.select",
    "prompt.submit.context"
  ],
  "introspection": {
    "engine_capabilities": "unavailable",
    "mcp_tools": "unavailable"
  },
  "native_acceptance": {
    "terminal": false,
    "desktop": false
  },
  "source": {
    "repository": "masonjames/siteworthy",
    "files": {
      ".claude-plugin/icon.png": "3ed31c4ed3e521a3602914daec7209aaafcfed6e3f3208ea78e45ab20c11772c",
      ".claude-plugin/plugin.json": "3c3a6c113fd2f744038e03648f1990b69be1b0f010969cebe4b464e78d532d63",
      "LICENSE": "2baf9f0b30c701ac4dd75afc1e0071d65b78431bb4d95082d82929ed83285788",
      "README.md": "33e0180215954c8f9f735756711a4bf968e890909cf8dfc16a48f7711dfe8868",
      "hooks/core.ts": "98b362da8391e7bf441de91b7c6076dfb7da15780c3eec52993e33a41ffc62e5",
      "hooks/hooks.json": "7be39021b8af0d08b9d8dfd0930c5cd3ea3689d61a2e8e3abd9807ab13b2062e",
      "hooks/register.tsx": "d5bbd9aa4af44da8a59962eb6c0287c916b9c7976d16bc1a25916abdc82cc07b",
      "tests/conformance.test.tsx": "a156b3472e6c40abb4fcdd0896c2682d47678b57fbd72a557a1284a57befd578",
      "tests/fixtures.ts": "25c178ff315d59bfb149d10e4f729f18b962f047a17f95d5701b251eaac15b2a",
      "tests/register.test.tsx": "3adf3520064ea8a133faeeac5c0dada9469b4123f60efbe4a47b19cedef97f86",
      "tests/scenarios.ts": "93af0b1d3cd7e5e09451cdb6737dae34640c4850145d7f6ed6869058b106fb38",
      "types/index.d.ts": "553a927ffc2ed133021953f78ef11f7f6a2131e611a9e4d2d3f5361a39eecd78"
    }
  }
} as const
