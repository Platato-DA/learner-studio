import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import LoginPage from "@/app/(auth)/login/page";
import RegisterPage from "@/app/(auth)/register/page";

const mocks = vi.hoisted(() => ({
  auth: {
    checkIsFirstUser: vi.fn(),
    fetchAuthStatus: vi.fn(),
    login: vi.fn(),
    register: vi.fn(),
  },
  router: { replace: vi.fn() },
}));

vi.mock("@/lib/auth", () => mocks.auth);
vi.mock("next/navigation", () => ({
  useRouter: () => mocks.router,
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

beforeEach(() => {
  mocks.auth.fetchAuthStatus.mockReset();
  mocks.auth.checkIsFirstUser.mockReset();
  mocks.auth.register.mockReset();
  mocks.auth.fetchAuthStatus.mockResolvedValue({
    enabled: true,
    authenticated: false,
  });
});

it("allows the first administrator to be set up when authentication is enabled", async () => {
  mocks.auth.checkIsFirstUser.mockResolvedValue(true);
  mocks.auth.register.mockResolvedValue({ ok: true });

  const login = render(<LoginPage />);
  await waitFor(() =>
    expect(mocks.router.replace).toHaveBeenCalledWith("/register"),
  );
  login.unmount();

  render(<RegisterPage />);
  const submit = await screen.findByRole("button", { name: "Create account" });
  fireEvent.change(screen.getByLabelText("Email or username"), {
    target: { value: "local-admin" },
  });
  for (const label of ["Password", "Confirm password"]) {
    fireEvent.change(screen.getByLabelText(label, { exact: true }), {
      target: { value: "example-admin-password" },
    });
  }
  fireEvent.click(submit);
  expect(mocks.auth.register).toHaveBeenCalledWith(
    "local-admin",
    "example-admin-password",
  );
  await waitFor(() =>
    expect(mocks.router.replace).toHaveBeenCalledWith("/login?registered=1"),
  );
});

it("keeps registration closed once the first account exists", async () => {
  mocks.auth.checkIsFirstUser.mockResolvedValue(false);
  render(<RegisterPage />);

  expect(await screen.findByText("Registration is closed")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Create account" })).toBeNull();
  expect(mocks.auth.register).not.toHaveBeenCalled();
});

it("takes a local user straight to the workspace", async () => {
  mocks.auth.fetchAuthStatus.mockResolvedValue({
    enabled: false,
    authenticated: true,
  });
  render(<RegisterPage />);

  await waitFor(() => expect(mocks.router.replace).toHaveBeenCalledWith("/"));
  expect(mocks.auth.checkIsFirstUser).not.toHaveBeenCalled();
});
