This is a [Next.js](https://nextjs.org) project bootstrapped with [`create-next-app`](https://nextjs.org/docs/app/api-reference/cli/create-next-app).

## Getting Started

First, run the development server:

```bash
npm run dev
# or
yarn dev
# or
pnpm dev
# or
bun dev
```

Open [http://localhost:3000](http://localhost:3000) with your browser to see the result.

The Rental Intake search uses the backend when these local environment variables are configured:

```bash
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000
NEXT_PUBLIC_SUPABASE_URL=<your Supabase API URL>
NEXT_PUBLIC_SUPABASE_ANON_KEY=<your Supabase public anonymous key>
```

All browser API calls use the current Supabase session. Never bundle a shared
administrator JWT in `NEXT_PUBLIC_*` configuration. Admin navigation and pages
require capabilities verified by `/api/v1/auth/session`; the API independently
checks each operation. Explicit administrator grants belong in server-managed
`app_metadata.permissions`, never user-editable metadata or an email/name check.

The Intake-to-Results path currently sends budget, bedroom, and move-in constraints to `POST /api/v1/listings/search`. Direct access to the results page still shows the deterministic mock dataset.

You can start editing the page by modifying `app/page.tsx`. The page auto-updates as you edit the file.

This project uses [`next/font`](https://nextjs.org/docs/app/building-your-application/optimizing/fonts) to automatically optimize and load [Geist](https://vercel.com/font), a new font family for Vercel.

## Learn More

To learn more about Next.js, take a look at the following resources:

- [Next.js Documentation](https://nextjs.org/docs) - learn about Next.js features and API.
- [Learn Next.js](https://nextjs.org/learn) - an interactive Next.js tutorial.

You can check out [the Next.js GitHub repository](https://github.com/vercel/next.js) - your feedback and contributions are welcome!

## Deploy on Vercel

The easiest way to deploy your Next.js app is to use the [Vercel Platform](https://vercel.com/new?utm_medium=default-template&filter=next.js&utm_source=create-next-app&utm_campaign=create-next-app-readme) from the creators of Next.js.

Check out our [Next.js deployment documentation](https://nextjs.org/docs/app/building-your-application/deploying) for more details.
