# Rendered from the tools template: change it there, then `copier update`.
# The toolchain comes from the tools flake; `nix flake update tools` bumps it.
{
  description = "docsys";

  inputs.tools.url = "github:Skl8em/tools";

  outputs =
    { tools, ... }:
    {
      devShells = tools.lib.forAllSystems (system: {
        default = tools.lib.mkDevShell {
          inherit system;
          languages = [
            "python"
            "markdown"
          ];
        };
      });
    };
}
