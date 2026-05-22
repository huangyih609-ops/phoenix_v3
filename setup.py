"""
Phoenix v3 - 三层多智能体融合架构

解决单智能体上下文混乱、工具调用低效、运行状态丢失、运维排错缓慢问题，
统一承载四大业务场景：终端配置美化、机器人运维排错、前端UI代码重构、知识库智能问答。
"""

from setuptools import setup, find_packages

with open("README.md", "r", encoding="utf-8") as f:
    long_description = f.read()

setup(
    name="phoenix-v3",
    version="3.0.0",
    author="Phoenix Team",
    description="Phoenix v3 三层多智能体融合架构",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/phoenix-v3",
    packages=find_packages(),
    python_requires=">=3.8",
    install_requires=[
        "pyyaml>=6.0",
    ],
    entry_points={
        "console_scripts": [
            "phoenix=main:main",
        ],
    },
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Developers",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.8",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
    ],
)
