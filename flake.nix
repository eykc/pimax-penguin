{
  outputs = { self }: {
    nixosModules.default = import ./integration;
  };
}
