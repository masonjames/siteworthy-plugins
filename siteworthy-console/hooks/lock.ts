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
    "version": "0.29.0"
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
      ".claude-plugin/plugin.json": "aa25d86cfdec594c67878cc57057ba5cc9dd4529a1d0601a847de4efd976ca77",
      "LICENSE": "2baf9f0b30c701ac4dd75afc1e0071d65b78431bb4d95082d82929ed83285788",
      "README.md": "095229e4bc3838ca7844f6399f1abae520812e55ff2d01c82126e57da7cb1dc4",
      "hooks/core.ts": "9848fc46f6ce0713a79ac522ff23f611669d7571dc827a90585478a9471baed1",
      "hooks/hooks.json": "7be39021b8af0d08b9d8dfd0930c5cd3ea3689d61a2e8e3abd9807ab13b2062e",
      "hooks/register.tsx": "4f2f35efe7691f35bd0298805d8fb2a0d9b29fb73257b54a2dc7debedb25f774",
      "tests/conformance.test.tsx": "bfa3cd2199da514c406d69bbde405d31de54450a1acc66f6f8999334005e3683",
      "tests/fixtures.ts": "25c178ff315d59bfb149d10e4f729f18b962f047a17f95d5701b251eaac15b2a",
      "tests/register.test.tsx": "6262753b1a2d40176ded5e825c058f6e39562dbc4b20f67188733e18a86258e8",
      "tests/scenarios.ts": "aa3c56f491a69290212113c5a39a16c28c371713850a22d496c0a6bea5dd59a9",
      "types/index.d.ts": "553a927ffc2ed133021953f78ef11f7f6a2131e611a9e4d2d3f5361a39eecd78"
    }
  }
} as const
