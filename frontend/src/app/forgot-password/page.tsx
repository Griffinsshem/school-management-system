import type { Metadata } from "next";

import { Card } from "@/components/ui";

import { ForgotPasswordForm } from "./forgot-password-form";

export const metadata: Metadata = { title: "Forgot your password" };

export default function ForgotPasswordPage() {
  return (
    <Card title="Forgot your password?">
      <ForgotPasswordForm />
    </Card>
  );
}
