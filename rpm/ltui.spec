Name:           ltui
Version:        1.1.0
Release:        1%{?dist}
Summary:        A terminal user interface client for Lemmy

License:        MIT
URL:            https://github.com/clorteau/ltui
Source:         %{url}/releases/download/%{version}/%{name}-%{version}.tar.gz

BuildArch:      noarch
BuildRequires:  python3-devel
BuildRequires:  python3dist(pytest)
BuildRequires:  python3dist(pytest-asyncio)
# To open links in the terminal (w3m shows images).
Suggests:       w3m

%description
ltui is a terminal user interface client for Lemmy, the federated link
aggregator. It covers the features of the Lemmy web UI: browsing feeds,
communities and users, reading and writing posts and comments, voting,
saving, the inbox and private messages, search, community and site
moderation, and account settings. Images are displayed inline in terminals
that support the kitty graphics protocol or sixel.


%prep
%autosetup -p1


%generate_buildrequires
%pyproject_buildrequires


%build
%pyproject_wheel


%install
%pyproject_install
%pyproject_save_files -l ltui


%check
%pyproject_check_import
export LTUI_CONFIG="$PWD/test-config.json"
%pytest -p no:cacheprovider tests


%files -f %{pyproject_files}
%doc README.md
%{_bindir}/ltui


%changelog
* Fri Jan 01 2027 Clem Lorteau <ltui@lorteau.fr> - 1.1.0-1
- Open web links in a terminal browser, with ctrl+q to return to ltui

* Thu Dec 31 2026 Clem Lorteau <ltui@lorteau.fr> - 1.0.1-1
- Fix a crash when leaving a list while it is still loading

* Sun Dec 27 2026 Clem Lorteau <ltui@lorteau.fr> - 1.0.0-1
- Initial package
