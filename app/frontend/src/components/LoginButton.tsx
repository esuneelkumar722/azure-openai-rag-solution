import { useMsal } from "@azure/msal-react";
import { Button } from "@fluentui/react-components";
import { Person24Regular, SignOut24Regular } from "@fluentui/react-icons";

interface LoginButtonProps {
  scope: string;
}

export function LoginButton({ scope }: LoginButtonProps) {
  const { instance, accounts } = useMsal();
  const isLoggedIn = accounts.length > 0;
  const userName = accounts[0]?.name ?? accounts[0]?.username ?? "";

  const handleLogin = () => instance.loginRedirect({ scopes: [scope] });
  const handleLogout = () => instance.logoutRedirect();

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
    <Button appearance="primary" icon={<Person24Regular />} onClick={handleLogin}>
      Sign in
    </Button>
  );
}
