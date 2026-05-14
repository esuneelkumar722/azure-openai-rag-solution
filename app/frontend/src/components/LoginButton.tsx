import { useMsal } from "@azure/msal-react";
import { Button } from "@fluentui/react-components";
import { Person24Regular, SignOut24Regular } from "@fluentui/react-icons";
import { clearAllSessions } from "../utils/sessionHistory";

interface LoginButtonProps {
  scope: string;
}

export function LoginButton({ scope }: LoginButtonProps) {
  const { instance, accounts } = useMsal();
  const isLoggedIn = accounts.length > 0;
  const userName = accounts[0]?.name ?? accounts[0]?.username ?? "";

  const handleLogin = () =>
    instance.loginRedirect(scope ? { scopes: [scope] } : { scopes: [] });

  const handleLogout = () => {
    // Drop the previous user's locally cached conversations before AAD redirects
    // away — otherwise the next signed-in user on the same browser would inherit
    // them. Cosmos-backed history is per-user and unaffected.
    clearAllSessions();
    instance.logoutRedirect({
      postLogoutRedirectUri: window.location.origin,
    });
  };

  return isLoggedIn ? (
    <Button
      appearance="subtle"
      icon={<SignOut24Regular />}
      onClick={handleLogout}
      title={`Signed in as ${userName}`}
    >
      {userName.split(" ")[0]}
    </Button>
  ) : (
    <Button
      appearance="primary"
      icon={<Person24Regular />}
      onClick={handleLogin}
    >
      Sign in
    </Button>
  );
}
