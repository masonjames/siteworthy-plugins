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
  "descriptions_sha256": "80a26017ba08bedaf8759f86b39d13eec59dce2cd0e422fb1fdfbed0552170b7",
  "package": {
    "name": "siteworthy-console",
    "version": "0.31.0"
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
      ".claude-plugin/plugin.json": "e6672f8bbe13afb2ac00054aa0878205010f3c04f9df305e3c16b8b051652262",
      "LICENSE": "2baf9f0b30c701ac4dd75afc1e0071d65b78431bb4d95082d82929ed83285788",
      "README.md": "095229e4bc3838ca7844f6399f1abae520812e55ff2d01c82126e57da7cb1dc4",
      "hooks/core.ts": "55da302ab578049f66778c8d0bf4ad4ca77b22238987d964aebae8beac0664b9",
      "hooks/hooks.json": "7be39021b8af0d08b9d8dfd0930c5cd3ea3689d61a2e8e3abd9807ab13b2062e",
      "hooks/register.tsx": "db3be387f31b75dc3341a0c04cfab4d1d584e317baac987010ac7992c0e26361",
      "tests/conformance.test.tsx": "bfa3cd2199da514c406d69bbde405d31de54450a1acc66f6f8999334005e3683",
      "tests/fixtures.ts": "25c178ff315d59bfb149d10e4f729f18b962f047a17f95d5701b251eaac15b2a",
      "tests/register.test.tsx": "c94e9a2e4dbf8006cd59c3e380035405d8f0f97c89eba9f1c2608b3c5e19bc91",
      "tests/scenarios.ts": "aa3c56f491a69290212113c5a39a16c28c371713850a22d496c0a6bea5dd59a9",
      "types/index.d.ts": "553a927ffc2ed133021953f78ef11f7f6a2131e611a9e4d2d3f5361a39eecd78"
    }
  }
} as const
