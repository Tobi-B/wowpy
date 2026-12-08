from setuptools import setup

setup(
    name='wowpy',
    version='0.1.0',
    author='Tobias Bruns',
    author_email="tbbruns@gmx.de",
    packages=['wowpy', 'wowpy.dashboard', 'wowpy.test', 'wowsim'],
    package_data={'wowpy.dashboard': ['static/*'], 'wowsim': ['static/*']},
    entry_points={'console_scripts': ['wowpy-run = wowpy.run:main']},
    license='LICENSE',
    description='Python package for simple robot control with blockpy etc.',
    long_description=open('README.md').read(),
    install_requires=[
        "bleak",
        "numpy",
        "fastapi",
        "uvicorn[standard]",
    ],
    extras_require={
        "test": ["pytest", "httpx"],
        # The simulated robot and its viewer (US-009). Kept as an extra so
        # someone who only drives real hardware does not carry it; it needs
        # nothing beyond the core today, and the viewer's three.js comes from
        # a CDN like Blockly does.
        "sim": [],
    },
)
