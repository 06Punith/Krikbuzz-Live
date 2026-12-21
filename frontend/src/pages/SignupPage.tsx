import { AuthForm } from "../components/auth/AuthForm";
import { usePageTitle } from "../hooks/usePageTitle";

export function SignupPage() {
  usePageTitle("Create fan account");
  return <AuthForm mode="signup" />;
}
