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
    "version": "0.25.0"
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
      ".claude-plugin/plugin.json": "8a91b6871678fd2912f3ef6274a680a17b5766d864f2efb6d4e3c499d265e625",
      "LICENSE": "2baf9f0b30c701ac4dd75afc1e0071d65b78431bb4d95082d82929ed83285788",
      "README.md": "33e0180215954c8f9f735756711a4bf968e890909cf8dfc16a48f7711dfe8868",
      "hooks/core.ts": "9723fd07d056f16b51d0ff910299aa24c11534c1424cc5fd1a537db020ea5121",
      "hooks/hooks.json": "7be39021b8af0d08b9d8dfd0930c5cd3ea3689d61a2e8e3abd9807ab13b2062e",
      "hooks/register.tsx": "64094ac8a7ddaacf4495cb2f3e870712b3ceb53b888ad60c90506dfd9dbbe70f",
      "tests/conformance.test.tsx": "9df218dfab42ee3f740fa4c063a627d5ed99a1cffde3fdcf29a2cdc7b3f56b87",
      "tests/fixtures.ts": "25c178ff315d59bfb149d10e4f729f18b962f047a17f95d5701b251eaac15b2a",
      "tests/register.test.tsx": "6cc308cb9719aebd1ec86ea709146c3cd1e60a01ca9376a077d3ea2122597ee2",
      "tests/scenarios.ts": "aa3723c90bdeaf246c9fde6ebe584f96879972f4aeba92b1142ffd8806ca17ac",
      "types/index.d.ts": "553a927ffc2ed133021953f78ef11f7f6a2131e611a9e4d2d3f5361a39eecd78"
    }
  }
} as const
