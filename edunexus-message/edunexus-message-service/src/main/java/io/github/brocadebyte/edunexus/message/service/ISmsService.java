package io.github.brocadebyte.edunexus.message.service;

import io.github.brocadebyte.edunexus.api.dto.sms.SmsInfoDTO;
import io.github.brocadebyte.edunexus.api.dto.user.UserDTO;
import io.github.brocadebyte.edunexus.message.domain.po.NoticeTemplate;

import java.util.List;

public interface ISmsService {
    void sendMessageByTemplate(NoticeTemplate noticeTemplate, List<UserDTO> users);

    void sendMessage(SmsInfoDTO smsInfoDTO);

    void sendMessageAsync(SmsInfoDTO smsInfoDTO);
}
