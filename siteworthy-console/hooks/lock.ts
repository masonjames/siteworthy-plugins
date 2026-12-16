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
    "version": "0.23.0"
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
      ".claude-plugin/plugin.json": "a200d595a677256e5a8e60aa0361ada77b6f42d8e21ab2d7fbb88030a8565b67",
      "LICENSE": "2baf9f0b30c701ac4dd75afc1e0071d65b78431bb4d95082d82929ed83285788",
      "README.md": "33e0180215954c8f9f735756711a4bf968e890909cf8dfc16a48f7711dfe8868",
      "hooks/core.ts": "966e450d0d38229a52a49a218f6e6583e59153c7aa3a1a5a8291fab34d67e3cf",
      "hooks/hooks.json": "7be39021b8af0d08b9d8dfd0930c5cd3ea3689d61a2e8e3abd9807ab13b2062e",
      "hooks/register.tsx": "d5bbd9aa4af44da8a59962eb6c0287c916b9c7976d16bc1a25916abdc82cc07b",
      "tests/conformance.test.tsx": "efe5a594c0918f80a3d41abf9d6232956cff00ec280bf15a38e52dd65200d0df",
      "tests/fixtures.ts": "25c178ff315d59bfb149d10e4f729f18b962f047a17f95d5701b251eaac15b2a",
      "tests/register.test.tsx": "3adf3520064ea8a133faeeac5c0dada9469b4123f60efbe4a47b19cedef97f86",
      "tests/scenarios.ts": "131dd8c79919627d8fe1aff74b6b6d6c8b89e1d8bc5478e271fd0476d740bae1",
      "types/index.d.ts": "553a927ffc2ed133021953f78ef11f7f6a2131e611a9e4d2d3f5361a39eecd78"
    }
  }
} as const
