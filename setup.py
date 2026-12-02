from setuptools import find_packages, setup

from lab_integration import __version__ as version

with open("requirements.txt") as f:
    install_requires = [
        line.strip() for line in f if line.strip() and not line.strip().startswith("#")
    ]

setup(
    name="lab_integration",
    version=version,
    description="Lab analyzer integration for Frappe/ERPNext (Lab Analyzer doctype + results API)",
    author="Rasiin Technology",
    author_email="dev@example.com",
    packages=find_packages(),
    zip_safe=False,
    include_package_data=True,
    install_requires=install_requires,
)
