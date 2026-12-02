import Link from "next/link";

import { Card } from "@/components/ui";

// Any address that is not a page of this site. Next.js sends it with a 404
// status and a "noindex" tag. It says nothing about whether a record exists:
// records another school owns are refused by the API, never by this page.
export default function NotFound() {
  return (
    <Card title="Page not found">
      <p className="mb-6">
        There is no page at this address. Check the link, or start again from the home page.
      </p>
      <Link href="/" className="font-semibold text-link underline underline-offset-4">
        Go to the home page
      </Link>
    </Card>
  );
}
