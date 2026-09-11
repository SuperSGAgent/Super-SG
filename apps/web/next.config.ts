import type { NextConfig } from "next";
import path from "node:path";

const nextConfig: NextConfig = {
  turbopack: {
    root: path.resolve(__dirname, "../.."),
  },
  async redirects() {
    return ["/", "/listings/new", "/rentals/list-property", "/settings"].map((source) => ({
      source,
      destination: "/rentals",
      permanent: false,
    }));
  },
};

export default nextConfig;
