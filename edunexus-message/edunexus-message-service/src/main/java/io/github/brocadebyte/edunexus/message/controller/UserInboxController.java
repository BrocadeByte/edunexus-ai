package io.github.brocadebyte.edunexus.message.controller;


import io.github.brocadebyte.edunexus.common.domain.dto.PageDTO;
import io.github.brocadebyte.edunexus.message.domain.dto.UserInboxDTO;
import io.github.brocadebyte.edunexus.message.domain.dto.UserInboxFormDTO;
import io.github.brocadebyte.edunexus.message.domain.query.UserInboxQuery;
import io.github.brocadebyte.edunexus.message.service.IUserInboxService;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.tags.Tag;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.*;

/**
 * <p>
 * 用户通知记录 前端控制器
 * </p>
 */
@RequiredArgsConstructor
@RestController
@RequestMapping("/inboxes")
@Tag(name = "用户收件箱接口")
public class UserInboxController {

    private final IUserInboxService inboxService;

    @PostMapping
    @Operation(summary = "发送私信")
    public Long sentMessageToUser(@RequestBody UserInboxFormDTO userInboxFormDTO){
        return inboxService.sentMessageToUser(userInboxFormDTO);
    }

    @Operation(summary = "分页查询收件箱")
    @GetMapping
    public PageDTO<UserInboxDTO> queryUserInBoxesPage(UserInboxQuery query){
        return inboxService.queryUserInBoxesPage(query);
    }
}