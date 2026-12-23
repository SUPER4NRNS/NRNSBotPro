# coding=utf-8
import re
from alibabacloud_green20220302.client import Client
from alibabacloud_green20220302 import models
from alibabacloud_tea_openapi.models import Config
from alibabacloud_tea_util import models as util_models
import json
import uuid
from app.scripts.AliyunBanwords.config import ACCESS_KEY_ID, ACCESS_KEY_SECRET  # 导入配置文件中的 AccessKey

class TextAutoRoute:

    @staticmethod
    def bwaly(massage0) -> str:
        """调用公聊评论内容检测专业版，并返回 RiskLevel。"""
        service_parameters = {
            'content': massage0,
            'dataId': str(uuid.uuid1())
        }
        if service_parameters.get("content") is None or len(service_parameters.get("content").strip()) == 0:
            print("text moderation content is empty")
            return None
        text_moderation_request = models.TextModerationPlusRequest(
            service='comment_detection_pro',
            service_parameters=json.dumps(service_parameters)
        )
        runtime = util_models.RuntimeOptions()
        runtime.read_timeout = 10000
        runtime.connect_timeout = 10000
        last_error = None

        for region_id in ('cn-shanghai', 'cn-beijing'):
            try:
                config = Config(
                    access_key_id=ACCESS_KEY_ID,
                    access_key_secret=ACCESS_KEY_SECRET,
                    connect_timeout=3000,
                    read_timeout=6000,
                    region_id=region_id,
                    endpoint=f'green-cip.{region_id}.aliyuncs.com'
                )
                client = Client(config)
                response = client.text_moderation_plus_with_options(
                    text_moderation_request, runtime
                )
                if response and response.status_code == 200 and response.body:
                    result = response.body
                    if result.code == 200 and result.data:
                        risk_level = result.data.risk_level
                        print(f'公聊评论内容检测专业版调用成功，risk_level={risk_level}')
                        return risk_level
                    last_error = f'code={result.code}, message={result.message}'
                else:
                    last_error = f'HTTP {getattr(response, "status_code", "unknown")}'
            except Exception as err:
                # 网络或地域异常也进入下一地域，而不是直接放弃回退。
                last_error = err
        print(f'公聊评论内容检测专业版调用失败：{last_error}')
        return None

    def remove_urls(text):
        """
        从文本中去掉所有网址链接
        :param text: 包含网址链接的文本字符串
        :return: 去掉链接后的文本字符串
        """
        # 正则表达式匹配 URL 链接
        url_pattern = r'https?://\S+|www\.\S+'
        # 使用 re.sub 替换链接为空字符串
        cleaned_text = re.sub(url_pattern, '', text)
        return cleaned_text

    def bwalyplus0(msg):
        msg=TextAutoRoute.remove_urls(msg)
        a = TextAutoRoute.bwaly(msg)
        if a == "high":
            print('信息高风险违规')
            return True
        elif a == "medium":
            print("信息中风险违规")
            return True
        elif a == "low":
            print("信息低风险违规")
            return True
        else:
            print("没问题")
            return False

    def bwalyplus(msg):
        # 如果 msg 超过 600 字，进行切割
        chunks = [msg[i:i+590] for i in range(0, len(msg), 590)]

        # 依次调用 TextAutoRoute.bwalyplus0(msg)，如果任何一段返回 True，则返回 True
        for chunk in chunks:
            if TextAutoRoute.bwalyplus0(chunk):
                return True

        # 如果所有段都返回 False，则最终返回 False
        return False


    def main(self):
        result = TextAutoRoute.bwalyplus(input())
        print(result)


if __name__ == '__main__':
    TextAutoRoute.main(0)
