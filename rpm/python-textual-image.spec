# Dependency of ltui that is not packaged in Fedora.
Name:           python-textual-image
Version:        0.14.4
Release:        1%{?dist}
Summary:        Render images in the terminal with Rich and Textual

License:        LGPL-3.0-or-later
URL:            https://github.com/lnqs/textual-image
Source:         %{pypi_source textual_image}

BuildArch:      noarch
BuildRequires:  python3-devel

%global _description %{expand:
textual-image renders images in the terminal through the Kitty Terminal
Graphics Protocol or Sixel, with a Unicode half-block fallback, as Rich
renderables and Textual widgets.}

%description %_description

%package -n python3-textual-image
Summary:        %{summary}

%description -n python3-textual-image %_description


%prep
%autosetup -p1 -n textual_image-%{version}
# Upstream pins uv_build~=0.11; any recent uv_build builds it.
sed -i 's/"uv_build~=[^"]*"/"uv_build"/' pyproject.toml
# Library modules, not scripts: drop their ambiguous "env python" shebangs.
sed -i '1{/^#!/d}' textual_image/__main__.py textual_image/demo/*.py


%generate_buildrequires
%pyproject_buildrequires -x textual


%build
%pyproject_wheel


%install
%pyproject_install
%pyproject_save_files -l textual_image


%check
%pyproject_check_import


%files -n python3-textual-image -f %{pyproject_files}
%doc README.md


%changelog
* Sun Dec 27 2026 Clem Lorteau <ltui@lorteau.fr> - 0.14.4-1
- Initial package
